#!/bin/sh
# Runs once, on an empty data volume. The image already created the app database
# `datafoundry` (named after POSTGRES_USER). This adds the read-only role that DataSources
# connect as (CLAUDE.md rule 9); benchmark loaders grant it SELECT.
set -eu

psql -v ON_ERROR_STOP=1 -v reader_password="$DATAFOUNDRY_READER_PASSWORD" \
  --username "$POSTGRES_USER" --dbname postgres <<'SQL'
CREATE ROLE datafoundry_reader LOGIN PASSWORD :'reader_password';
SQL
