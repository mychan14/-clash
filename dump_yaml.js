// YAML -> JSON helper (YAML superset includes JSON)
const fs = require('fs');
const Y = require('yaml');
try {
  const d = Y.parse(fs.readFileSync(process.argv[2], 'utf8'));
  process.stdout.write(JSON.stringify(d || {}));
} catch (e) {
  process.stderr.write(String(e));
  process.stdout.write('{}');
}
