#!/usr/bin/env bash
# A stand-in provider binary for provider-release.yml. CI uploads it for both
# architectures; test_provider_release.py sets FAKE_* to make it misbehave.
set -euo pipefail

default_schema='{
  "config_schema_version": 1,
  "provider": "anolis-provider-fake",
  "provider_version": "1.2.3",
  "schema": {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object"}
}'

case "${1:-}" in
  --version) echo "${FAKE_VERSION-anolis-provider-fake 1.2.3}" ;;
  --config-schema)
    printf '%s' "${FAKE_SCHEMA-$default_schema}"
    exit "${FAKE_SCHEMA_RC:-0}"
    ;;
  *) exit 2 ;;
esac
