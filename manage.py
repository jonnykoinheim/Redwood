#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import os
import sys


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    missing = [d for d in ("config", "crm", os.path.join("crm", "migrations"), os.path.join("crm", "templates"))
               if not os.path.isdir(os.path.join(here, d))]
    if missing:
        sys.exit("These folders are missing next to manage.py: " + ", ".join(missing)
                 + ". Upload the whole redwood-funding-network folder, including its sub-folders, to the top of your repository.")
    """Run administrative tasks."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
