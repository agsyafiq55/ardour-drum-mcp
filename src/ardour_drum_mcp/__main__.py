import logging
import sys


def main() -> None:
    # stdout carries the MCP protocol, so every log line must go to stderr.
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    from .server import server

    server.run()


if __name__ == "__main__":
    main()
