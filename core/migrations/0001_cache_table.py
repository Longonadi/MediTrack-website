"""Create the database cache table used by the sign-in lockout.

`manage.py createcachetable` only creates tables for caches configured in the *current*
settings, so running it from a computer that uses the in-memory cache does nothing. Creating the
table in a migration means every database that has been migrated has it, whichever cache the
machine running `migrate` is configured with. The name must match CACHES["default"]["LOCATION"]
for the database cache in config/settings.py.
"""
from django.core.management.commands.createcachetable import Command as CreateCacheTable
from django.db import migrations

CACHE_TABLE = "meditrack_cache"


def create_cache_table(apps, schema_editor):
    # Does nothing if the table already exists.
    command = CreateCacheTable()
    command.verbosity = 0
    command.create_table(schema_editor.connection.alias, CACHE_TABLE, dry_run=False)


def drop_cache_table(apps, schema_editor):
    if CACHE_TABLE in schema_editor.connection.introspection.table_names():
        schema_editor.execute(f"DROP TABLE {schema_editor.quote_name(CACHE_TABLE)}")


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [migrations.RunPython(create_cache_table, drop_cache_table)]
