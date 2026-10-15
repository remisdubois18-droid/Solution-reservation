#!/usr/bin/env python3
"""Point d'entrée des commandes d'administration de PRJ-RESCO."""
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "resco.settings")
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        os.environ.setdefault("RESCO_ENV", "test")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
