"""Compare the pinned versions in this repo with the newest published releases.

Reads the pins from gradle.properties, the build scripts, and the Gradle wrapper.
Asks Maven and the Gradle release feed for the newest stable release of each,
then prints a table. Writes no files and changes no pins.

Run from the repo root:

    py tools/check_versions.py
"""

from __future__ import annotations

import json
import re
import urllib.request
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT_SECONDS = 20
STABLE = re.compile(r"^\d+(\.\d+)*$")
GRADLE_CURRENT_URL = "https://services.gradle.org/versions/current"
GRADLE_PLUGIN_PORTAL = "https://plugins.gradle.org/m2"
FABRIC_MAVEN = "https://maven.fabricmc.net"
ARCHITECTURY_MAVEN = "https://maven.architectury.dev"
NEOFORGED_MAVEN = "https://maven.neoforged.net/releases"
ISXANDER_MAVEN = "https://maven.isxander.dev/releases"
BLAMEJARED_MAVEN = "https://maven.blamejared.com"
TERRAFORMERS_MAVEN = "https://maven.terraformersmc.com/releases"


@dataclass(frozen=True)
class Check:
    name: str
    pinned_in: str
    pinned: Callable[[], str]
    newest: Callable[[], str]
    note: str = ""


def read_text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def base_version(text: str) -> str:
    """Return the version before any loader suffix such as ``+1.21.1``."""
    return text.split("+", 1)[0].strip()


def property_value(key: str) -> str:
    match = re.search(rf"^{re.escape(key)}=(.+)$", read_text("gradle.properties"), re.MULTILINE)
    if match is None:
        raise ValueError(f"gradle.properties has no {key}")
    return base_version(match.group(1))


def plugin_version(relative: str, plugin_id: str) -> str:
    match = re.search(rf'id\s+"{re.escape(plugin_id)}"\s+version\s+"([^"]+)"', read_text(relative))
    if match is None:
        raise ValueError(f"{relative} has no plugin {plugin_id}")
    return match.group(1)


def wrapper_version() -> str:
    match = re.search(r"gradle-([\d.]+)-(?:bin|all)\.zip", read_text("gradle/wrapper/gradle-wrapper.properties"))
    if match is None:
        raise ValueError("gradle-wrapper.properties has no Gradle distribution")
    return match.group(1)


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "blue-recipe-book-check-versions"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.read()


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def newest_maven(metadata_url: str, suffix: str = "", prefix: str = "") -> str:
    """Return the highest stable version in a maven-metadata.xml.

    With ``suffix``, only versions ending in it count, and the suffix is removed
    before comparing. With ``prefix``, only versions starting with it count.
    """
    root = ElementTree.fromstring(fetch(metadata_url))
    stable: list[str] = []
    for node in root.iter("version"):
        version = (node.text or "").strip()
        if suffix:
            if not version.endswith(suffix):
                continue
            version = version[: -len(suffix)]
        elif "+" in version:
            continue
        if prefix and not version.startswith(prefix):
            continue
        if STABLE.match(version):
            stable.append(version)
    if not stable:
        raise ValueError("no stable release in the metadata")
    return max(stable, key=version_key)


def newest_gradle() -> str:
    return str(json.loads(fetch(GRADLE_CURRENT_URL))["version"])


def plugin_check(name: str, relative: str, plugin_id: str, metadata_url: str, note: str = "") -> Check:
    return Check(
        name,
        relative,
        lambda: plugin_version(relative, plugin_id),
        lambda: newest_maven(metadata_url),
        note,
    )


def library_check(
    name: str,
    key: str,
    metadata_url: str,
    suffix: str = "",
    prefix: str = "",
    note: str = "",
) -> Check:
    return Check(
        name,
        "gradle.properties",
        lambda: property_value(key),
        lambda: newest_maven(metadata_url, suffix=suffix, prefix=prefix),
        note,
    )


CHECKS = (
    Check("Gradle wrapper", "gradle/wrapper/gradle-wrapper.properties", wrapper_version, newest_gradle),
    plugin_check(
        "Loom",
        "build.gradle",
        "dev.architectury.loom",
        f"{ARCHITECTURY_MAVEN}/dev/architectury/architectury-loom/maven-metadata.xml",
        note="Loom is not tied to one Minecraft version. Read its release notes for 1.21.1 support before moving.",
    ),
    plugin_check(
        "Architectury plugin",
        "build.gradle",
        "architectury-plugin",
        f"{ARCHITECTURY_MAVEN}/architectury-plugin/architectury-plugin.gradle.plugin/maven-metadata.xml",
    ),
    plugin_check(
        "Shadow (NeoForge)",
        "neoforge/build.gradle",
        "com.gradleup.shadow",
        f"{GRADLE_PLUGIN_PORTAL}/com/gradleup/shadow/com.gradleup.shadow.gradle.plugin/maven-metadata.xml",
    ),
    plugin_check(
        "Shadow (Fabric)",
        "fabric/build.gradle",
        "com.gradleup.shadow",
        f"{GRADLE_PLUGIN_PORTAL}/com/gradleup/shadow/com.gradleup.shadow.gradle.plugin/maven-metadata.xml",
    ),
    plugin_check(
        "Mod publish plugin",
        "neoforge/build.gradle",
        "me.modmuss50.mod-publish-plugin",
        f"{GRADLE_PLUGIN_PORTAL}/me/modmuss50/mod-publish-plugin/me.modmuss50.mod-publish-plugin.gradle.plugin/maven-metadata.xml",
    ),
    library_check(
        "NeoForge",
        "neoforge_version",
        f"{NEOFORGED_MAVEN}/net/neoforged/neoforge/maven-metadata.xml",
        prefix="21.1.",
        note="Compared only within the 21.1 line that matches Minecraft 1.21.1.",
    ),
    library_check(
        "Architectury",
        "architectury_version",
        f"{ARCHITECTURY_MAVEN}/dev/architectury/architectury-neoforge/maven-metadata.xml",
        prefix="13.",
        note="Compared only within the 13.x line this build uses for 1.21.1. A higher major may target a later game version.",
    ),
    library_check(
        "YetAnotherConfigLib",
        "yacl_version",
        f"{ISXANDER_MAVEN}/dev/isxander/yet-another-config-lib/maven-metadata.xml",
        suffix="+1.21.1-neoforge",
        note="Only the 1.21.1 NeoForge artifact is compared. The Fabric artifact is separate.",
    ),
    library_check(
        "JEI",
        "jei_version",
        f"{BLAMEJARED_MAVEN}/mezz/jei/jei-1.21.1-neoforge/maven-metadata.xml",
        note="Only the 1.21.1 NeoForge artifact is compared.",
    ),
    library_check(
        "Fabric API",
        "fabric_api_version",
        f"{FABRIC_MAVEN}/net/fabricmc/fabric-api/fabric-api/maven-metadata.xml",
        suffix="+1.21.1",
    ),
    library_check(
        "Fabric Loader",
        "fabric_loader_version",
        f"{FABRIC_MAVEN}/net/fabricmc/fabric-loader/maven-metadata.xml",
        note="Not tied to one Minecraft version. Check its release notes before moving.",
    ),
    library_check(
        "ModMenu",
        "modmenu_version",
        f"{TERRAFORMERS_MAVEN}/com/terraformersmc/modmenu/maven-metadata.xml",
        prefix="11.",
        note="Compared only within the 11.x line. 21.x targets a later game version.",
    ),
)


def compare(pinned: str, newest: str) -> str:
    if not STABLE.match(pinned):
        return "pin is not a plain version"
    if version_key(pinned) == version_key(newest):
        return "current"
    if version_key(pinned) < version_key(newest):
        return "newer available"
    return "pin is ahead of the feed"


def evaluate(check: Check) -> tuple[str, str, str]:
    try:
        pinned = check.pinned()
    except (OSError, ValueError) as error:
        return "?", "?", f"error: {error}"
    try:
        newest = check.newest()
    except (OSError, ValueError, KeyError, SyntaxError) as error:
        return pinned, "?", f"error: {error}"
    return pinned, newest, compare(pinned, newest)


def main() -> None:
    results = [(check, *evaluate(check)) for check in CHECKS]
    headers = ("Name", "Pinned", "Newest", "Status", "Pinned in")
    rows = [headers, *[(c.name, pinned, newest, status, c.pinned_in) for c, pinned, newest, status in results]]
    widths = [max(len(str(row[index])) for row in rows) for index in range(len(headers))]
    for row in rows:
        print("  ".join(str(cell).ljust(width) for cell, width in zip(row, widths)).rstrip())

    notes = [(c.name, c.note) for c, _, _, status in results if c.note and status == "newer available"]
    if notes:
        print()
        print("Notes:")
        for name, note in notes:
            print(f"- {name}: {note}")

    print()
    print("Nothing was written. Newest is the highest stable release each source lists.")


if __name__ == "__main__":
    main()
