// JSON -> YAML helper (uses same yaml runtime as dump_yaml.js)
const fs = require('fs');
const Y = require('yaml');
const d = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
process.stdout.write(Y.stringify(d, { lineWidth: 0 }));
