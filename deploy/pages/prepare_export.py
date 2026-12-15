#!/usr/bin/env python3
"""Prepare a COPY of the Next.js app for static export to GitHub Pages.

Usage: python3 deploy/pages/prepare_export.py <source-dir> <basePath>

The copy is mutated only (the repository app/ is never touched):
- app/api/** and proxy.ts are removed (server-only; Pages cannot run them)
- next.config.ts gains output:'export', the requested basePath,
  trailingSlash:true (deep links survive refresh on Pages), unoptimized
  images, and PPR/cacheComponents disabled (incompatible with export)
- package.json postbuild is dropped in the copy (the CSP hash patcher
  targets the server build's routes-manifest, not a static export)

Runtime API calls from the exported pages will fail honestly (404s are
handled by the app's own error states); no behavior is faked.
"""

import json
import pathlib
import re
import shutil
import sys


def main() -> None:
    root = pathlib.Path(sys.argv[1]).resolve()
    base_path = sys.argv[2]
    assert (root / "app").is_dir(), f"not an app source tree: {root}"

    shutil.rmtree(root / "app" / "api", ignore_errors=True)
    (root / "proxy.ts").unlink(missing_ok=True)

    pkg_path = root / "package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    pkg.get("scripts", {}).pop("postbuild", None)
    pkg_path.write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")

    cfg_path = root / "next.config.ts"
    cfg = cfg_path.read_text(encoding="utf-8")
    if 'output: "export"' not in cfg:
        inject = (
            'const nextConfig: NextConfig = {\n'
            '  output: "export",\n'
            f'  basePath: "{base_path}",\n'
            "  images: { unoptimized: true },\n"
            "  trailingSlash: true,"
        )
        assert "const nextConfig: NextConfig = {" in cfg
        cfg = cfg.replace("const nextConfig: NextConfig = {", inject, 1)
    cfg = re.sub(r'basePath: "/SOFRA/[^"]*"', f'basePath: "{base_path}"', cfg)
    cfg = cfg.replace("cacheComponents: true,", "cacheComponents: false,")
    cfg = cfg.replace("partialPrefetching: true,", "partialPrefetching: false,")
    cfg_path.write_text(cfg, encoding="utf-8")
    print(f"EXPORT_PREPARED basePath={base_path} root={root}")


if __name__ == "__main__":
    main()
