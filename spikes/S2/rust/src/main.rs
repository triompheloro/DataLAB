// SPDX-License-Identifier: AGPL-3.0-or-later
//! Spike S2 (WP-S2): a free-grid sheet of 5 million filled cells as a CRDT document, measured in
//! the Rust library (yrs). Disposable code: never imported by product code.
//!
//! Usage: `s2-measure <structure> <rows> <columns> <seed>`, one process per structure so that
//! each memory figure starts from a clean process. Structures:
//! - `map`: one map per tab, keyed `row:column`;
//! - `blocks`: one document per block of 1,024 rows (collaboration.md, "Document structure");
//! - `ops`: cells outside the CRDT in a plain snapshot; the CRDT holds only an operation log.
//!
//! Prints one JSON object of measures.

use std::collections::HashMap;
use std::fmt::Write as _;
use std::sync::{Arc, Mutex};
use std::time::Instant;

use yrs::updates::decoder::Decode;
use yrs::{Any, Array, Doc, Map, ReadTxn, StateVector, Transact, Update};

const BLOCK_ROWS: u32 = 1024;
const EDITS: usize = 100_000;

/// splitmix64: a fixed seed gives the same cells on every run and in the browser script.
struct Seeded(u64);

impl Seeded {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
    fn below(&mut self, n: u64) -> u64 {
        self.next() % n
    }
}

/// A realistic mix: 60 % numbers, 30 % text, 10 % formulas (stored as their text).
enum Cell {
    Number(f64),
    Text(String),
}

fn cell(rng: &mut Seeded, row: u32) -> Cell {
    let kind = rng.below(10);
    if kind < 6 {
        Cell::Number((rng.below(10_000_000) as f64) / 100.0)
    } else if kind < 9 {
        let len = 3 + rng.below(10) as usize;
        Cell::Text(
            (0..len)
                .map(|_| char::from(b'a' + rng.below(26) as u8))
                .collect(),
        )
    } else {
        Cell::Text(format!("=SUM(A{}:C{})*1.2", row + 1, row + 1))
    }
}

fn any(value: &Cell) -> Any {
    match value {
        Cell::Number(n) => Any::Number((*n).into()),
        Cell::Text(t) => Any::String(t.as_str().into()),
    }
}

fn key(row: u32, column: u32) -> String {
    let mut found = String::with_capacity(12);
    let _ = write!(found, "{row}:{column}");
    found
}

fn rss_bytes() -> u64 {
    status_bytes("VmRSS:")
}

/// A memory figure of /proc/self/status: `VmRSS:` now, `VmHWM:` the peak.
fn status_bytes(field: &str) -> u64 {
    let status = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
    status
        .lines()
        .find_map(|line| line.strip_prefix(field))
        .and_then(|rest| {
            rest.trim()
                .trim_end_matches("kB")
                .trim()
                .parse::<u64>()
                .ok()
        })
        .map_or(0, |kb| kb * 1024)
}

fn millis(start: Instant) -> f64 {
    start.elapsed().as_secs_f64() * 1000.0
}

fn encode(doc: &Doc) -> Vec<u8> {
    doc.transact()
        .encode_state_as_update_v1(&StateVector::default())
}

fn load(bytes: &[u8]) -> Doc {
    let doc = Doc::new();
    let update = Update::decode_v1(bytes).expect("decodes");
    doc.transact_mut().apply_update(update).expect("applies");
    doc
}

fn apply(doc: &Doc, update: &[u8]) {
    doc.transact_mut()
        .apply_update(Update::decode_v1(update).expect("decodes"))
        .expect("applies");
}

/// One edit on `doc`, sent to `replica` as the editor sends it, from the update observer:
/// (edit ms, update bytes, replica apply ms, diff ms). The diff is what a resynchronising peer
/// asks for: an update from a state vector, which scans the document.
fn one_edit(
    doc: &Doc,
    replica: &Doc,
    row: u32,
    column: u32,
    value: &Cell,
) -> (f64, usize, f64, f64) {
    let sent: Arc<Mutex<Vec<u8>>> = Arc::default();
    let into = Arc::clone(&sent);
    doc.observe_update_v1("s2", move |_, event: &yrs::UpdateEvent| {
        into.lock().expect("lock").clone_from(&event.update);
    })
    .expect("observer");
    let before = doc.transact().state_vector();
    let start = Instant::now();
    insert(doc, row, column, value);
    let edited = millis(start);
    doc.unobserve_update_v1("s2").expect("observer");
    let update = sent.lock().expect("lock").clone();
    let start = Instant::now();
    apply(replica, &update);
    let applied = millis(start);
    let start = Instant::now();
    let diff = doc.transact().encode_state_as_update_v1(&before);
    let diff_ms = millis(start);
    assert!(!diff.is_empty());
    (edited, update.len(), applied, diff_ms)
}

struct Grid {
    rows: u32,
    columns: u32,
    cells: Vec<Cell>,
}

impl Grid {
    fn new(rows: u32, columns: u32, seed: u64) -> Self {
        let mut rng = Seeded(seed);
        let mut cells = Vec::with_capacity((rows * columns) as usize);
        for row in 0..rows {
            for _ in 0..columns {
                cells.push(cell(&mut rng, row));
            }
        }
        Self {
            rows,
            columns,
            cells,
        }
    }

    fn at(&self, row: u32, column: u32) -> &Cell {
        &self.cells[(row * self.columns + column) as usize]
    }

    fn fill(&self, doc: &Doc, rows: std::ops::Range<u32>) {
        let map = doc.get_or_insert_map("cells");
        let mut txn = doc.transact_mut();
        for row in rows {
            for column in 0..self.columns {
                map.insert(&mut txn, key(row, column), any(self.at(row, column)));
            }
        }
    }
}

/// Random overwrites of existing cells, each in its own transaction as a typing user makes them.
fn edits(grid: &Grid, rng: &mut Seeded, mut edit: impl FnMut(u32, u32, &Cell)) -> f64 {
    let start = Instant::now();
    for _ in 0..EDITS {
        let row = rng.below(u64::from(grid.rows)) as u32;
        let column = rng.below(u64::from(grid.columns)) as u32;
        let value = cell(rng, row);
        edit(row, column, &value);
    }
    millis(start)
}

fn insert(doc: &Doc, row: u32, column: u32, value: &Cell) {
    let map = doc.get_or_insert_map("cells");
    let mut txn = doc.transact_mut();
    map.insert(&mut txn, key(row, column), any(value));
}

fn measure_map(grid: &Grid, seed: u64) -> String {
    let doc = Doc::new();
    grid.fill(&doc, 0..grid.rows);
    let bytes = encode(&doc);
    drop(doc);
    let base = rss_bytes();
    let start = Instant::now();
    let loaded = load(&bytes);
    let load_ms = millis(start);
    let memory = rss_bytes().saturating_sub(base);
    let replica = load(&bytes);
    let mut rng = Seeded(seed ^ 0xED17);
    let value = cell(&mut rng, 0);
    let (edit_ms, update_bytes, replica_ms, diff_ms) = one_edit(&loaded, &replica, 4242, 7, &value);
    drop(replica);
    let edits_ms = edits(grid, &mut rng, |row, column, value| {
        insert(&loaded, row, column, value)
    });
    let after = encode(&loaded);
    drop(loaded);
    let compacted = encode(&load(&after)).len();
    format!(
        "{{\"structure\":\"map\",\"cells\":{},\"encoded_bytes\":{},\"load_ms\":{load_ms:.0},\
         \"memory_bytes\":{memory},\"edit_ms\":{edit_ms:.3},\"update_bytes\":{update_bytes},\
         \"replica_apply_ms\":{replica_ms:.3},\"diff_ms\":{diff_ms:.3},\"edits\":{EDITS},\"edits_ms\":{edits_ms:.0},\
         \"after_edits_bytes\":{},\"after_compaction_bytes\":{compacted}}}",
        grid.cells.len(),
        bytes.len(),
        after.len(),
    )
}

fn measure_blocks(grid: &Grid, seed: u64) -> String {
    let blocks: Vec<Vec<u8>> = (0..grid.rows.div_ceil(BLOCK_ROWS))
        .map(|block| {
            let doc = Doc::new();
            let start = block * BLOCK_ROWS;
            grid.fill(&doc, start..(start + BLOCK_ROWS).min(grid.rows));
            encode(&doc)
        })
        .collect();
    let total: usize = blocks.iter().map(Vec::len).sum();
    let largest = blocks.iter().map(Vec::len).max().unwrap_or(0);
    // Partial load first, on a clean heap: the block a client sees when it opens the sheet.
    let base = rss_bytes();
    let start = Instant::now();
    let first = load(&blocks[0]);
    let partial_ms = millis(start);
    let partial_memory = rss_bytes().saturating_sub(base);
    let replica = load(&blocks[0]);
    let mut rng = Seeded(seed ^ 0xED17);
    let value = cell(&mut rng, 0);
    let (edit_ms, update_bytes, replica_ms, diff_ms) = one_edit(&first, &replica, 42, 7, &value);
    drop(first);
    drop(replica);
    let base = rss_bytes();
    let start = Instant::now();
    let docs: Vec<Doc> = blocks.iter().map(|bytes| load(bytes)).collect();
    let load_ms = millis(start);
    let memory = rss_bytes().saturating_sub(base);
    let edits_ms = edits(grid, &mut rng, |row, column, value| {
        insert(&docs[(row / BLOCK_ROWS) as usize], row, column, value);
    });
    let after: Vec<Vec<u8>> = docs.iter().map(encode).collect();
    drop(docs);
    let after_total: usize = after.iter().map(Vec::len).sum();
    let compacted: usize = after.iter().map(|bytes| encode(&load(bytes)).len()).sum();
    format!(
        "{{\"structure\":\"blocks\",\"cells\":{},\"blocks\":{},\"encoded_bytes\":{total},\
         \"largest_block_bytes\":{largest},\"load_ms\":{load_ms:.0},\"memory_bytes\":{memory},\
         \"partial_load_ms\":{partial_ms:.1},\"partial_memory_bytes\":{partial_memory},\
         \"edit_ms\":{edit_ms:.3},\"update_bytes\":{update_bytes},\
         \"replica_apply_ms\":{replica_ms:.3},\"diff_ms\":{diff_ms:.3},\"edits\":{EDITS},\"edits_ms\":{edits_ms:.0},\
         \"after_edits_bytes\":{after_total},\"after_compaction_bytes\":{compacted}}}",
        grid.cells.len(),
        blocks.len(),
    )
}

/// A plain snapshot: per cell, row (u32), column (u16), tag (u8) and value.
fn snapshot(grid: &Grid) -> Vec<u8> {
    let mut out = Vec::with_capacity(grid.cells.len() * 12);
    for row in 0..grid.rows {
        for column in 0..grid.columns {
            out.extend_from_slice(&row.to_le_bytes());
            out.extend_from_slice(&(column as u16).to_le_bytes());
            match grid.at(row, column) {
                Cell::Number(n) => {
                    out.push(0);
                    out.extend_from_slice(&n.to_le_bytes());
                }
                Cell::Text(t) => {
                    out.push(1);
                    out.extend_from_slice(&(t.len() as u32).to_le_bytes());
                    out.extend_from_slice(t.as_bytes());
                }
            }
        }
    }
    out
}

fn read_snapshot(bytes: &[u8]) -> HashMap<(u32, u16), Cell> {
    fn take<'a>(bytes: &'a [u8], at: &mut usize, n: usize) -> &'a [u8] {
        let slice = &bytes[*at..*at + n];
        *at += n;
        slice
    }
    let mut cells = HashMap::new();
    let mut at = 0;
    while at < bytes.len() {
        let row = u32::from_le_bytes(take(bytes, &mut at, 4).try_into().expect("4 bytes"));
        let column = u16::from_le_bytes(take(bytes, &mut at, 2).try_into().expect("2 bytes"));
        let tag = take(bytes, &mut at, 1)[0];
        let value = if tag == 0 {
            Cell::Number(f64::from_le_bytes(
                take(bytes, &mut at, 8).try_into().expect("8 bytes"),
            ))
        } else {
            let len = u32::from_le_bytes(take(bytes, &mut at, 4).try_into().expect("4 bytes"));
            Cell::Text(
                String::from_utf8(take(bytes, &mut at, len as usize).to_vec()).expect("text"),
            )
        };
        cells.insert((row, column), value);
    }
    cells
}

fn op(row: u32, column: u32, value: &Cell) -> Any {
    let text = match value {
        Cell::Number(n) => format!("{row}:{column}:n{n}"),
        Cell::Text(t) => format!("{row}:{column}:t{t}"),
    };
    Any::String(text.into())
}

fn push(log: &Doc, row: u32, column: u32, value: &Cell) {
    let ops = log.get_or_insert_array("ops");
    let mut txn = log.transact_mut();
    ops.push_back(&mut txn, op(row, column, value));
}

fn measure_ops(grid: &Grid, seed: u64) -> String {
    let plain = snapshot(grid);
    let base = rss_bytes();
    let start = Instant::now();
    let cells = read_snapshot(&plain);
    let log = Doc::new();
    let load_ms = millis(start);
    let memory = rss_bytes().saturating_sub(base);
    let replica = Doc::new();
    let mut rng = Seeded(seed ^ 0xED17);
    let value = cell(&mut rng, 0);
    let before = log.transact().state_vector();
    let start = Instant::now();
    push(&log, 4242, 7, &value);
    let update = log.transact().encode_state_as_update_v1(&before);
    let edit_ms = millis(start);
    let start = Instant::now();
    apply(&replica, &update);
    let replica_ms = millis(start);
    let diff_ms = 0.0_f64;
    let edits_ms = edits(grid, &mut rng, |row, column, value| {
        push(&log, row, column, value)
    });
    let after = encode(&log).len();
    drop(cells);
    // Compaction folds the log into a new snapshot: the snapshot's size, with an empty log.
    format!(
        "{{\"structure\":\"ops\",\"cells\":{},\"encoded_bytes\":{},\"load_ms\":{load_ms:.0},\
         \"memory_bytes\":{memory},\"edit_ms\":{edit_ms:.3},\"update_bytes\":{},\
         \"replica_apply_ms\":{replica_ms:.3},\"diff_ms\":{diff_ms:.3},\"edits\":{EDITS},\"edits_ms\":{edits_ms:.0},\
         \"after_edits_bytes\":{},\"after_compaction_bytes\":{}}}",
        grid.cells.len(),
        plain.len(),
        update.len(),
        plain.len() + after,
        plain.len(),
    )
}

/// Writes the documents for the browser and relay measures: `map.bin`, `block-<n>.bin` and
/// `snapshot.bin`, all in the Yjs update format (v1) but the plain snapshot.
fn export(grid: &Grid, dir: &std::path::Path) {
    std::fs::create_dir_all(dir).expect("directory");
    let doc = Doc::new();
    grid.fill(&doc, 0..grid.rows);
    std::fs::write(dir.join("map.bin"), encode(&doc)).expect("written");
    drop(doc);
    for block in 0..grid.rows.div_ceil(BLOCK_ROWS) {
        let doc = Doc::new();
        let start = block * BLOCK_ROWS;
        grid.fill(&doc, start..(start + BLOCK_ROWS).min(grid.rows));
        std::fs::write(dir.join(format!("block-{block}.bin")), encode(&doc)).expect("written");
    }
    std::fs::write(dir.join("snapshot.bin"), snapshot(grid)).expect("written");
}

/// Loads exported documents in a fresh process: (load ms, resident bytes added).
fn load_exported(structure: &str, dir: &std::path::Path) -> String {
    let base = rss_bytes();
    let start = Instant::now();
    let kept: Vec<Doc>;
    let mut cells = HashMap::new();
    match structure {
        "load-map" => kept = vec![load(&std::fs::read(dir.join("map.bin")).expect("read"))],
        "load-blocks" => {
            let mut found = Vec::new();
            let mut block = 0;
            while let Ok(bytes) = std::fs::read(dir.join(format!("block-{block}.bin"))) {
                found.push(load(&bytes));
                block += 1;
            }
            kept = found;
        }
        _ => {
            cells = read_snapshot(&std::fs::read(dir.join("snapshot.bin")).expect("read"));
            kept = vec![Doc::new()];
        }
    }
    let load_ms = millis(start);
    let memory = rss_bytes().saturating_sub(base);
    let count = kept.len() + cells.len();
    format!(
        "{{\"structure\":\"{structure}\",\"documents_or_cells\":{count},\"load_ms\":{load_ms:.0},\"memory_bytes\":{memory}}}"
    )
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let structure = args.get(1).map_or("map", String::as_str);
    let rows: u32 = args.get(2).and_then(|v| v.parse().ok()).unwrap_or(100_000);
    let columns: u32 = args.get(3).and_then(|v| v.parse().ok()).unwrap_or(50);
    let seed: u64 = args.get(4).and_then(|v| v.parse().ok()).unwrap_or(2);
    if let Some(dir) = structure.strip_prefix("load-").and(args.get(5)) {
        println!("{}", load_exported(structure, std::path::Path::new(dir)));
        return;
    }
    let start = Instant::now();
    let grid = Grid::new(rows, columns, seed);
    let generate_ms = millis(start);
    if structure == "export" {
        let dir = args.get(5).map_or("data", String::as_str);
        export(&grid, std::path::Path::new(dir));
        return;
    }
    let found = match structure {
        "blocks" => measure_blocks(&grid, seed),
        "ops" => measure_ops(&grid, seed),
        _ => measure_map(&grid, seed),
    };
    let peak = status_bytes("VmHWM:");
    let head = format!("{{\"generate_ms\":{generate_ms:.0},\"peak_rss_bytes\":{peak},");
    println!("{}", found.replacen('{', &head, 1));
}
