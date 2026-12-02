// Targeted binary edits only; original tables and existing styles are retained.
import { readFileSync, writeFileSync } from 'node:fs';
import init, { HwpDocument } from './vendor/rhwp/rhwp.js';
import { patchCellsInPlace, blackenFilledCells } from './cell-patch.mjs';
import { enumerateTables, describeTable } from './cell-inspect.mjs';

await init({ module_or_path: readFileSync(new URL('./vendor/rhwp/rhwp_bg.wasm', import.meta.url)) });
globalThis.measureTextWidth = (font, text) => text.length * (parseFloat(font) || 10) * .55;
const [source, output] = process.argv.slice(2);
const values = JSON.parse(readFileSync(0, 'utf8'));
const sourceBytes = readFileSync(source);
const open = bytes => new HwpDocument(new Uint8Array(bytes));
const doc = open(sourceBytes);
const pagesBefore = doc.pageCount();
const tables = enumerateTables(doc).map(t => ({ ...t, ...describeTable(doc,t.sec,t.para,t.ctrl) }));
if (tables.length !== 6 || tables[1].rowCount !== 15 || tables[3].rowCount !== 7) throw Error('unsupported template structure');
const locations = {
  team_name:[1,0,4], name:[1,2,4], representative:[1,3,4], department:[1,3,11],
  phone:[1,4,4], email:[1,4,11], overview:[3,0,1], problem:[3,1,1],
  solution:[3,2,1], growth:[3,3,1], team:[3,4,1], images:[3,6,1],
};
const edits = [], expected = new Map();
for (const [key,value] of Object.entries(values)) if(value && !locations[key]) throw Error('unsupported nonempty field: '+key);
function setCell(tableIndex,row,col,value) {
  const t = tables[tableIndex];
  const cellIndex = t.indexByRowCol(row,col);
  if (cellIndex === undefined) throw Error('missing target cell');
  const count = doc.getCellParagraphCount(t.sec,t.para,t.ctrl,cellIndex);
  for (let i = count-1; i >= 1; i--) edits.push({section:t.sec,para:t.para,control:t.ctrl,cellIndex,cell_para:i,text:''});
  edits.push({section:t.sec,para:t.para,control:t.ctrl,cellIndex,text:value,collapse:true});
  expected.set(`${tableIndex}:${cellIndex}`,value);
}
for (const [key,location] of Object.entries(locations)) setCell(...location, values[key] || '');
// Remove sample names/student numbers/contact data from all four member rows.
for (const row of [8,9,10,11]) for(const col of [1,3,6,8,12,13]) setCell(1,row,col,'');
// Empty image slots and the unused second caption must not contain example text.
for (const [row,col] of [[5,1],[5,2],[6,2]]) setCell(3,row,col,'');
writeFileSync(output, sourceBytes, {flag:'wx'});
await patchCellsInPlace(output, edits);
blackenFilledCells(output, edits.filter(edit => edit.text));
const result = open(readFileSync(output));
const resultTables = enumerateTables(result).map(t=>({...t,...describeTable(result,t.sec,t.para,t.ctrl)}));
if (resultTables.length !== tables.length) throw Error('table count changed');
for (let ti=0; ti<tables.length; ti++) {
  const before=tables[ti], after=resultTables[ti];
  if (before.rowCount!==after.rowCount || before.colCount!==after.colCount || before.cells.length!==after.cells.length) throw Error('table dimensions changed');
  for(let ci=0; ci<before.cells.length;ci++) {
    const a=before.cells[ci], b=after.cells[ci];
    if(['row','col','rowSpan','colSpan'].some(k=>a[k]!==b[k])) throw Error('cell merge changed');
    const changed=expected.get(`${ti}:${ci}`);
    const normalize=s=>s.replace(/\r\n?/g,'\n').trim();
    if(normalize(b.text)!==normalize(changed ?? a.text)) throw Error(`cell readback mismatch ${ti}:${ci}`);
  }
}
console.log(JSON.stringify({fields:Object.values(values).filter(Boolean).length,checkedCells:expected.size,tables:tables.length,pagesBefore,pages:result.pageCount()}));
doc.free(); result.free();
