#!/usr/bin/env python3
"""Package vscode-sat/ into a standards-compliant .vsix archive without needing npm/vsce."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

EXT_DIR = Path(__file__).resolve().parent

CONTENT_TYPES_XML = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json" />
  <Default Extension=".md" ContentType="text/markdown" />
  <Default Extension=".vsixmanifest" ContentType="text/xml" />
</Types>
"""


def build_manifest(pkg: dict) -> str:
    name = escape(pkg["name"])
    publisher = escape(pkg["publisher"])
    version = escape(pkg["version"])
    display_name = escape(pkg["displayName"])
    description = escape(pkg["description"])
    categories = escape(",".join(pkg.get("categories", [])))
    engine = escape(pkg.get("engines", {}).get("vscode", "^1.70.0"))

    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}" />
    <DisplayName>{display_name}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Tags>sat,propositional-logic,cnf</Tags>
    <Categories>{categories}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="ui,workspace" />
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value="" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def main() -> None:
    pkg = json.loads((EXT_DIR / "package.json").read_text(encoding="utf-8"))
    out_path = EXT_DIR / f"{pkg['name']}-{pkg['version']}.vsix"

    files = [
        "package.json",
        "language-configuration.json",
        "README.md",
        "syntaxes/sat.tmLanguage.json",
    ]

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES_XML)
        zf.writestr("extension.vsixmanifest", build_manifest(pkg))
        for rel in files:
            zf.write(EXT_DIR / rel, f"extension/{rel}")

    print(f"Built {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
