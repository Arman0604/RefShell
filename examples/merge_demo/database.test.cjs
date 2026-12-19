const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');

test('the declared database has a readiness check', () => {
  const manifest = fs.readFileSync('compose.yaml', 'utf8');
  assert.match(manifest, /container_name: postgres-db/);
  assert.match(manifest, /pg_isready/);
});
