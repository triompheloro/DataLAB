// SPDX-License-Identifier: AGPL-3.0-or-later
//! The native side of the cross-target test (#155, decision 6). It builds `scratch` documents and
//! updates with `dl-doc` and yrs, records what native Rust gives for each (materialised bytes,
//! refusals), and checks that the committed fixture is exactly that. The Python and WebAssembly
//! tests replay the fixture and must give the same (`FR-COLLAB-003`).
//!
//! `DL_UPDATE_FIXTURES=1 cargo test -p dl-py` rewrites the fixture.

use std::fmt::Write as _;
use std::path::PathBuf;

use dl_doc::scratch::SCRATCH;
use dl_doc::{BlockId, Document, PartId};
use serde_json::{Value, json};
use yrs::updates::decoder::Decode;
use yrs::{
    Any, Array, Doc, Map, MapPrelim, MapRef, Out, ReadTxn, Text, TextPrelim, Transact,
    TransactionMut, Update, WriteTxn,
};

use crate::shared::{self, Problem, StoredBlock};

const FIXTURE: &str = "tests/fixtures/cross_target.json";

fn hex(bytes: &[u8]) -> String {
    bytes.iter().fold(String::new(), |mut out, byte| {
        let _ = write!(out, "{byte:02x}");
        out
    })
}

fn problem(problem: Option<Problem>) -> Value {
    problem.map_or(
        Value::Null,
        |p| json!({ "code": p.code, "node": p.node, "limit": p.limit }),
    )
}

fn grid(index: u32) -> BlockId {
    BlockId {
        path: "grid".to_owned(),
        index,
    }
}

/// A stored document: the root state and the states of the blocks.
struct Stored {
    root: Vec<u8>,
    blocks: Vec<(BlockId, Vec<u8>)>,
}

impl Stored {
    fn of(document: &Document, blocks: &[u32]) -> Self {
        Self {
            root: document.encode(&PartId::Root).unwrap(),
            blocks: blocks
                .iter()
                .map(|index| {
                    let state = document.encode(&PartId::Block(grid(*index))).unwrap();
                    (grid(*index), state)
                })
                .collect(),
        }
    }

    fn open(&self) -> Document {
        let blocks: Vec<(BlockId, &[u8])> = self
            .blocks
            .iter()
            .map(|(id, state)| (id.clone(), state.as_slice()))
            .collect();
        Document::open(&SCRATCH, 1, &self.root, &blocks).unwrap()
    }

    fn shared(&self) -> Vec<StoredBlock<&[u8]>> {
        self.blocks
            .iter()
            .map(|(id, state)| StoredBlock {
                path: id.path.clone(),
                index: id.index,
                state: state.as_slice(),
            })
            .collect()
    }

    fn json(&self) -> Value {
        let blocks: Vec<Value> = self
            .blocks
            .iter()
            .map(|(id, state)| json!({ "path": id.path, "index": id.index, "state": hex(state) }))
            .collect();
        json!({ "root": hex(&self.root), "blocks": blocks })
    }
}

/// A change made by editor `client` on a copy of one part, as a browser does with Yjs. Each
/// update has its own editor, so that they can all be applied together.
fn edit(
    client: u64,
    state: &[u8],
    root: &str,
    change: impl FnOnce(&mut TransactionMut, MapRef),
) -> Vec<u8> {
    let doc = Doc::with_client_id(client);
    doc.transact_mut()
        .apply_update(Update::decode_v1(state).unwrap())
        .unwrap();
    let before = doc.transact().state_vector();
    {
        let mut txn = doc.transact_mut();
        let map = txn.get_or_insert_map(root);
        change(&mut txn, map);
    }
    doc.transact().encode_state_as_update_v1(&before)
}

fn child(txn: &TransactionMut, parent: &MapRef, key: &str) -> MapRef {
    match parent.get(txn, key) {
        Some(Out::YMap(map)) => map,
        other => panic!("{key} is not a map: {other:?}"),
    }
}

fn item(txn: &TransactionMut, content: &MapRef, id: &str) -> MapRef {
    child(txn, &child(txn, &child(txn, content, "items"), "items"), id)
}

fn add_item(txn: &mut TransactionMut, content: &MapRef, id: &str) {
    let items = child(txn, content, "items");
    match items.get(txn, "order") {
        Some(Out::YArray(order)) => order.push_back(txn, Any::from(id)),
        other => panic!("order is not an array: {other:?}"),
    };
    let record = child(txn, &items, "items").insert(
        txn,
        id,
        MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
    );
    record.insert(txn, "text", TextPrelim::new("new"));
    record.insert(
        txn,
        "props",
        MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
    );
}

fn title(txn: &TransactionMut, content: &MapRef) -> yrs::TextRef {
    match content.get(txn, "title") {
        Some(Out::YText(text)) => text,
        other => panic!("title is not a text: {other:?}"),
    }
}

fn rich_content() -> Value {
    json!({
        "kind": "scratch",
        "schema_version": 2,
        "content": {
            "title": "Café ☕ 𝔘nicode — \"quoted\"\n\ttabs",
            "settings": { "seed": 0.1 },
            "items": [
                { "id": "i_aaaaaa", "text": "first", "done": true, "rank": -3.25,
                  "label": "ünï", "status": "open", "props": { "colour": "red" } },
                { "id": "i_bbbbbb", "text": "", "done": false, "rank": 1e6,
                  "label": "", "status": "closed", "props": {} },
                { "id": "i_cccccc", "text": "1/3 = 0.333…", "rank": 0.000_001,
                  "props": {} }
            ],
            "tags": { "g_1": { "name": "alpha" }, "g_zz": { "name": "β" } },
            "grid": [[0, 0, "a"], [3, 7, "b"], [13, 2, "c — ω"], [61, 0, "last"]]
        }
    })
}

fn rich() -> Document {
    Document::from_content(&SCRATCH, 1, &rich_content()).unwrap()
}

/// The rich document without cells: replacement does not handle blocks.
fn plain_content() -> Value {
    let mut content = rich_content();
    content["content"]["grid"] = json!([]);
    content
}

/// The client id of every replacement's update.
const REPLACER: u64 = 91;

/// What `replace` gives natively for `content` on the stored root, and what the document then
/// materialises to.
fn replacement(name: &str, from: &str, root: &[u8], content: &[u8], client: u64) -> Value {
    match shared::replace("scratch", root, content, client) {
        Ok(update) => {
            let mut document = Document::open(&SCRATCH, 5, root, &[]).unwrap();
            document.apply(&PartId::Root, &update).unwrap();
            json!({
                "name": name, "kind": "scratch", "from": from,
                "content": String::from_utf8(content.to_vec()).unwrap(),
                "client": client, "update": hex(&update),
                "materialised": String::from_utf8(document.materialise_bytes().unwrap()).unwrap(),
                "problem": null,
            })
        }
        Err(refused) => json!({
            "name": name, "kind": "scratch", "from": from,
            "content": String::from_utf8_lossy(content), "client": client,
            "update": null, "materialised": null, "problem": problem(Some(refused)),
        }),
    }
}

/// The replacements and the comparisons of the fixture.
fn operations(documents: &[(&str, Stored)]) -> (Vec<Value>, Vec<Value>) {
    let root = |name: &str| &documents.iter().find(|(n, _)| *n == name).unwrap().1.root;
    let content = |name: &str| {
        let stored = &documents.iter().find(|(n, _)| *n == name).unwrap().1;
        shared::materialise("scratch", &stored.root, stored.shared()).unwrap()
    };
    let target = |change: &dyn Fn(&mut Value)| {
        let mut target = plain_content();
        change(&mut target);
        target.to_string().into_bytes()
    };
    let changed = target(&|t| {
        t["content"]["title"] = json!("Café, ☕ 𝔘nicode");
        t["content"]["items"].as_array_mut().unwrap().remove(1);
        t["content"]["items"].as_array_mut().unwrap().swap(0, 1);
        t["content"]["items"][0]["text"] = json!("1/3 ≈ 0.333");
        t["content"]["tags"] = json!({ "g_1": { "name": "ALPHA" }, "g_new": {} });
        t["content"]["settings"] = json!({});
    });
    let too_long = target(&|t| t["content"]["title"] = json!("x".repeat(201)));
    let replacements = vec![
        replacement("to_changed", "plain", root("plain"), &changed, REPLACER),
        replacement(
            "to_itself",
            "plain",
            root("plain"),
            &content("plain"),
            REPLACER,
        ),
        replacement(
            "from_empty",
            "empty",
            root("empty"),
            &content("plain"),
            REPLACER,
        ),
        replacement(
            "to_empty",
            "plain",
            root("plain"),
            &content("empty"),
            REPLACER,
        ),
        replacement(
            "content_breaks_kind",
            "plain",
            root("plain"),
            &too_long,
            REPLACER,
        ),
        replacement(
            "content_has_cells",
            "plain",
            root("plain"),
            &content("rich"),
            REPLACER,
        ),
        replacement(
            "state_names_blocks",
            "rich",
            root("rich"),
            &content("empty"),
            REPLACER,
        ),
        replacement("client_used", "plain", root("plain"), &changed, 1),
        replacement("client_range", "plain", root("plain"), &changed, 1 << 53),
        replacement("not_json", "plain", root("plain"), b"{", REPLACER),
    ];
    let pair = |name: &str, a: &[u8], b: &[u8]| match shared::diff("scratch", a, b) {
        Ok(found) => json!({
            "name": name, "kind": "scratch",
            "a": String::from_utf8_lossy(a), "b": String::from_utf8_lossy(b),
            "changes": String::from_utf8(found).unwrap(), "problem": null,
        }),
        Err(refused) => json!({
            "name": name, "kind": "scratch",
            "a": String::from_utf8_lossy(a), "b": String::from_utf8_lossy(b),
            "changes": null, "problem": problem(Some(refused)),
        }),
    };
    let diffs = vec![
        pair("empty_to_rich", &content("empty"), &content("rich")),
        pair("plain_to_changed", &content("plain"), &changed),
        pair("rich_to_edited", &content("rich"), &content("rich_edited")),
        pair("rich_to_itself", &content("rich"), &content("rich")),
        pair("changed_to_plain", &changed, &content("plain")),
        pair(
            "signed_zero",
            br#"{"content":{"items":[{"id":"i_aaaaaa","rank":0.0}]},"kind":"scratch","schema_version":2}"#,
            br#"{"content":{"items":[{"id":"i_aaaaaa","rank":-0.0}]},"kind":"scratch","schema_version":2}"#,
        ),
        pair("not_json", b"{", &content("rich")),
        pair("breaks_kind", &too_long, &content("rich")),
    ];
    (replacements, diffs)
}

type Case = (&'static str, Option<u32>, Vec<u8>);

/// Every update of the fixture, applied to the rich document: its name, the block it is sent to
/// and its bytes.
fn updates(stored: &Stored) -> Vec<Case> {
    let mut updates = accepted(stored);
    updates.extend(refused_values(stored));
    updates.extend(refused_parts(stored));
    updates.push(("malformed", None, vec![0xff, 0x01, 0x02]));
    updates
}

/// Changes the schema accepts.
fn accepted(stored: &Stored) -> Vec<Case> {
    let root = stored.root.as_slice();
    let block0 = &stored.blocks[0].1;
    vec![
        (
            "title_insert",
            None,
            edit(101, root, "content", |txn, c| {
                title(txn, &c).insert(txn, 0, "» ");
            }),
        ),
        (
            "add_item",
            None,
            edit(102, root, "content", |txn, c| add_item(txn, &c, "i_dddddd")),
        ),
        (
            "set_scalars",
            None,
            edit(103, root, "content", |txn, c| {
                let record = item(txn, &c, "i_cccccc");
                record.insert(txn, "done", true);
                record.insert(txn, "rank", 2.5e-3);
                record.insert(txn, "status", "closed");
            }),
        ),
        (
            "cell_in_block",
            Some(0),
            edit(104, block0, "cells", |txn, cells| {
                cells.insert(txn, "1:4", "new cell");
            }),
        ),
    ]
}

/// Changes refused for a value of the content.
fn refused_values(stored: &Stored) -> Vec<Case> {
    let root = stored.root.as_slice();
    vec![
        (
            "title_too_long",
            None,
            edit(105, root, "content", |txn, c| {
                title(txn, &c).insert(txn, 0, &"x".repeat(200));
            }),
        ),
        (
            "unknown_field",
            None,
            edit(106, root, "content", |txn, c| {
                item(txn, &c, "i_aaaaaa").insert(txn, "colourful", true);
            }),
        ),
        (
            "bad_identifier",
            None,
            edit(107, root, "content", |txn, c| add_item(txn, &c, "x")),
        ),
        (
            "wrong_type",
            None,
            edit(108, root, "content", |txn, c| {
                item(txn, &c, "i_aaaaaa").insert(txn, "done", "yes");
            }),
        ),
        (
            "out_of_range",
            None,
            edit(109, root, "content", |txn, c| {
                item(txn, &c, "i_aaaaaa").insert(txn, "rank", 2e6);
            }),
        ),
        (
            "not_finite",
            None,
            edit(110, root, "content", |txn, c| {
                item(txn, &c, "i_aaaaaa").insert(txn, "rank", f64::NAN);
            }),
        ),
        (
            "not_allowed",
            None,
            edit(111, root, "content", |txn, c| {
                item(txn, &c, "i_aaaaaa").insert(txn, "status", "maybe");
            }),
        ),
        (
            "too_many_tags",
            None,
            edit(112, root, "content", |txn, c| {
                let tags = child(txn, &c, "tags");
                for n in 10..19 {
                    let tag = tags.insert(
                        txn,
                        format!("g_{n}"),
                        MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
                    );
                    tag.insert(txn, "name", "t");
                }
            }),
        ),
    ]
}

/// Changes refused for the part they change.
fn refused_parts(stored: &Stored) -> Vec<Case> {
    let root = stored.root.as_slice();
    let block0 = &stored.blocks[0].1;
    vec![
        (
            "header",
            None,
            edit(113, root, "meta", |txn, meta| {
                meta.insert(txn, "kind", "other");
            }),
        ),
        (
            "outside_block",
            Some(0),
            edit(114, block0, "cells", |txn, cells| {
                cells.insert(txn, "9:0", "far");
            }),
        ),
        (
            "cell_too_long",
            Some(0),
            edit(115, block0, "cells", |txn, cells| {
                cells.insert(txn, "2:2", "y".repeat(51));
            }),
        ),
        (
            "not_indexed",
            Some(5),
            edit(116, &[0, 0], "cells", |_, _| {}),
        ),
        (
            "unknown_part",
            Some(99),
            edit(117, &[0, 0], "cells", |_, _| {}),
        ),
    ]
}

/// What native Rust gives for every document and update.
fn cases() -> Value {
    let empty = Document::new(&SCRATCH, 7);
    let rich = rich();
    let plain = Document::from_content(&SCRATCH, 1, &plain_content()).unwrap();
    let stored = Stored::of(&rich, &[0, 3, 15]);
    let mut documents = vec![
        ("empty", Stored::of(&empty, &[])),
        ("rich", Stored::of(&rich, &[0, 3, 15])),
        ("plain", Stored::of(&plain, &[])),
    ];

    let mut checked = Vec::new();
    let mut edited = stored.open();
    for (name, block, update) in updates(&stored) {
        let part = block.map_or(PartId::Root, |index| PartId::Block(grid(index)));
        let native = stored.open().apply(&part, &update).err();
        let expected = native.map(|rejection| {
            let (code, limit) = shared::rule_code(rejection.rule);
            Problem {
                code,
                node: rejection.node,
                limit,
            }
        });
        let through = shared::validate(
            "scratch",
            &stored.root,
            stored.shared(),
            block.map(|index| ("grid".to_owned(), index)),
            &update,
        )
        .unwrap();
        assert_eq!(through, expected, "{name}");
        if expected.is_none() {
            edited.apply(&part, &update).unwrap();
        }
        checked.push(json!({
            "name": name,
            "block": block.map(|index| json!({ "path": "grid", "index": index })),
            "update": hex(&update),
            "problem": problem(expected),
        }));
    }
    documents.push(("rich_edited", Stored::of(&edited, &[0, 3, 15])));
    let (replacements, diffs) = operations(&documents);

    let documents: Vec<Value> = documents
        .into_iter()
        .map(|(name, stored)| {
            let native = stored.open().materialise_bytes().unwrap();
            let through = shared::materialise("scratch", &stored.root, stored.shared()).unwrap();
            assert_eq!(through, native, "{name}");
            json!({
                "name": name,
                "stored": stored.json(),
                "materialised": String::from_utf8(native).unwrap(),
            })
        })
        .collect();

    // Refusals of a whole document: a block not given, an unknown kind, bytes that are no state.
    let unloaded = shared::materialise::<&[u8]>("scratch", &stored.root, vec![]).err();
    let unknown = shared::materialise::<&[u8]>("nope", &stored.root, vec![]).err();
    let garbage = shared::materialise::<&[u8]>("scratch", &[0xff, 0xfe], vec![]).err();
    assert!(unloaded.is_some() && unknown.is_some() && garbage.is_some());
    let refused = json!([
        { "name": "block_not_given", "kind": "scratch", "root": hex(&stored.root),
          "problem": problem(unloaded) },
        { "name": "unknown_kind", "kind": "nope", "root": hex(&stored.root),
          "problem": problem(unknown) },
        { "name": "not_a_state", "kind": "scratch", "root": "fffe", "problem": problem(garbage) },
    ]);

    json!({
        "kind": "scratch",
        "documents": documents,
        "base": "rich",
        "updates": checked,
        "refused": refused,
        "replacements": replacements,
        "diffs": diffs,
    })
}

#[test]
fn native_results_are_the_committed_fixture_fr_collab_003() {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(FIXTURE);
    let generated = serde_json::to_string_pretty(&cases()).unwrap() + "\n";
    if std::env::var_os("DL_UPDATE_FIXTURES").is_some() {
        std::fs::write(&path, &generated).unwrap();
    }
    let committed = std::fs::read_to_string(&path).unwrap();
    assert!(
        committed == generated,
        "{FIXTURE} differs from the native results; regenerate it with DL_UPDATE_FIXTURES=1"
    );
}

#[test]
fn the_fixture_covers_every_kind_of_refusal_fr_collab_003() {
    let cases = cases();
    let codes: std::collections::BTreeSet<String> = cases["updates"]
        .as_array()
        .unwrap()
        .iter()
        .chain(cases["refused"].as_array().unwrap())
        .filter_map(|case| case["problem"]["code"].as_str().map(str::to_owned))
        .collect();
    for code in [
        "too_long",
        "unknown_field",
        "bad_identifier",
        "wrong_type",
        "out_of_range",
        "not_finite",
        "not_allowed",
        "too_many",
        "header",
        "outside_block",
        "not_indexed",
        "unknown_part",
        "malformed",
        "block_not_loaded",
        "unknown_kind",
    ] {
        assert!(
            codes.contains(code),
            "no case refused with {code}: {codes:?}"
        );
    }
}

#[test]
fn replacing_gives_the_target_content_and_refuses_what_it_cannot_fr_ver_002() {
    let cases = cases();
    let by_name = |name: &str| {
        cases["replacements"]
            .as_array()
            .unwrap()
            .iter()
            .find(|case| case["name"] == name)
            .unwrap()
            .clone()
    };
    // The update leaves the document exactly as the target content, normalised.
    for name in ["to_changed", "to_itself", "from_empty", "to_empty"] {
        let case = by_name(name);
        let target: Value = serde_json::from_str(case["content"].as_str().unwrap()).unwrap();
        let wanted = Document::from_content(&SCRATCH, 1, &target)
            .unwrap()
            .materialise_bytes()
            .unwrap();
        assert_eq!(
            case["materialised"].as_str().unwrap().as_bytes(),
            wanted,
            "{name}"
        );
    }
    let codes: Vec<(&str, &str)> = [
        ("content_breaks_kind", "too_long"),
        ("content_has_cells", "not_loaded"),
        ("state_names_blocks", "not_loaded"),
        ("not_json", "malformed"),
    ]
    .to_vec();
    for (name, code) in codes {
        assert_eq!(by_name(name)["problem"]["code"], code, "{name}");
    }
    assert_eq!(by_name("content_breaks_kind")["problem"]["limit"], 200);
    assert_eq!(by_name("content_has_cells")["problem"]["node"], "grid");
    let unknown = shared::replace("nope", &[0, 0], b"{}", 1).unwrap_err();
    assert_eq!(unknown.code, "unknown_kind");
}

#[test]
fn diffing_lists_what_differs_by_anchor_fr_ver_002() {
    let cases = cases();
    let diffs = cases["diffs"].as_array().unwrap();
    let find = |name: &str| diffs.iter().find(|case| case["name"] == name).unwrap();
    let changes: Value =
        serde_json::from_str(find("rich_to_edited")["changes"].as_str().unwrap()).unwrap();
    let paths: Vec<&str> = changes
        .as_array()
        .unwrap()
        .iter()
        .map(|change| change["path"].as_str().unwrap())
        .collect();
    assert!(
        paths.contains(&"grid/1:4") && paths.contains(&"title"),
        "{paths:?}"
    );
    assert_eq!(find("rich_to_itself")["changes"], "[]");
    assert_eq!(find("not_json")["problem"]["code"], "malformed");
    assert_eq!(find("breaks_kind")["problem"]["code"], "too_long");
    assert_eq!(
        shared::diff("nope", b"{}", b"{}").unwrap_err().code,
        "unknown_kind"
    );
}

#[test]
fn a_created_document_materialises_empty_fr_collab_003() {
    let state = shared::create("scratch", 3).unwrap();
    let content = shared::materialise::<&[u8]>("scratch", &state, vec![]).unwrap();
    assert_eq!(
        content,
        Document::new(&SCRATCH, 3).materialise_bytes().unwrap()
    );
    assert_eq!(shared::create("nope", 3).unwrap_err().code, "unknown_kind");
    assert_eq!(shared::kinds(), vec!["scratch"]);
}

#[test]
fn crate_declares_the_project_licence_nfr_mnt_004() {
    assert_eq!(env!("CARGO_PKG_LICENSE"), "AGPL-3.0-or-later");
}
