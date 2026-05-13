"""Entry point so ``python -m v2ray2yaml`` works without installation."""

from v2ray2yaml.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
