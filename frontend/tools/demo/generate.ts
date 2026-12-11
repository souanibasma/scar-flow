/** Development tool: simulates six months of fictional activity and writes the demo data set used by the backend.
 *  Run with: npm run demo:generate */
import { writeFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import { seed } from './seed'

const db = seed(new Date('2026-11-29T21:00:00+01:00').getTime())
writeFileSync('../backend/app/demo/demo.json.gz', gzipSync(JSON.stringify(db), { level: 9 }))
console.log(Object.keys(db.orders).length, 'orders,', db.movements.length, 'movements')
