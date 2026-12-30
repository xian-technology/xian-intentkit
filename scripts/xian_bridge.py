"""Run one v4 tool request via stdin, keeping runtime logs out of the result."""

import asyncio
import json
import sys
from contextlib import redirect_stdout


def main() -> None:
    with redirect_stdout(sys.stderr):
        from intentkit.tools.xian.bridge import catalog, invoke

        if sys.argv[1:] == ["--catalog"]:
            result = catalog()
        elif sys.argv[1:] == ["--provision"]:
            from intentkit.wallets.xian import create_xian_wallet

            result = create_xian_wallet(json.load(sys.stdin)["network"])
        else:
            result = asyncio.run(invoke(json.load(sys.stdin)))
    json.dump(result, sys.stdout, indent=2, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
