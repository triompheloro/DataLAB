// SPDX-License-Identifier: AGPL-3.0-or-later
//! The test-only `scratch` kind: an ordered list of items with text and properties, a keyed
//! collection of tags and a grid of cells in blocks. It exercises every node of the framework
//! and serves the sync service's and the document store's tests until real kinds exist. It is
//! compiled only in tests or with the `scratch` feature.

use serde_json::Value;

use crate::schema::{Blocks, Collection, Field, IdRule, Node, Past, Scalar, Schema};

const PROPS: &[Field] = &[Field {
    name: "colour",
    node: Node::Scalar(Scalar::String { max_chars: 20 }),
}];

const ITEM: &[Field] = &[
    Field {
        name: "text",
        node: Node::Text { max_chars: 1000 },
    },
    Field {
        name: "done",
        node: Node::Scalar(Scalar::Bool),
    },
    Field {
        name: "rank",
        node: Node::Scalar(Scalar::Number {
            min: -1e6,
            max: 1e6,
        }),
    },
    Field {
        name: "label",
        node: Node::Scalar(Scalar::String { max_chars: 40 }),
    },
    Field {
        name: "status",
        node: Node::Scalar(Scalar::Choice(&["open", "closed"])),
    },
    Field {
        name: "props",
        node: Node::Record(PROPS),
    },
];

static ITEMS: Collection = Collection {
    ids: IdRule {
        prefix: "i_",
        min: 6,
        max: 12,
    },
    item: ITEM,
    max_items: 50,
    ordered: true,
};

static TAGS: Collection = Collection {
    ids: IdRule {
        prefix: "g_",
        min: 1,
        max: 8,
    },
    item: &[Field {
        name: "name",
        node: Node::Scalar(Scalar::String { max_chars: 30 }),
    }],
    max_items: 10,
    ordered: false,
};

// 62 rows, not a multiple of the block size, so that the last block is partly addressable.
static GRID: Blocks = Blocks {
    rows_per_block: 4,
    max_rows: 62,
    max_columns: 8,
    cell: Scalar::String { max_chars: 50 },
};

const SETTINGS: &[Field] = &[Field {
    name: "seed",
    node: Node::Scalar(Scalar::Number { min: 0.0, max: 1e9 }),
}];

const ROOT: &[Field] = &[
    Field {
        name: "title",
        node: Node::Text { max_chars: 200 },
    },
    Field {
        name: "settings",
        node: Node::Record(SETTINGS),
    },
    Field {
        name: "items",
        node: Node::Collection(&ITEMS),
    },
    Field {
        name: "tags",
        node: Node::Collection(&TAGS),
    },
    Field {
        name: "grid",
        node: Node::Blocks(&GRID),
    },
];

const V1_ITEM: &[Field] = &[
    Field {
        name: "text",
        node: Node::Text { max_chars: 1000 },
    },
    Field {
        name: "done",
        node: Node::Scalar(Scalar::Bool),
    },
    Field {
        name: "name",
        node: Node::Scalar(Scalar::String { max_chars: 40 }),
    },
    Field {
        name: "props",
        node: Node::Record(PROPS),
    },
];

static V1_ITEMS: Collection = Collection {
    ids: IdRule {
        prefix: "i_",
        min: 6,
        max: 12,
    },
    item: V1_ITEM,
    max_items: 50,
    ordered: true,
};

const V1_ROOT: &[Field] = &[
    Field {
        name: "title",
        node: Node::Text { max_chars: 200 },
    },
    Field {
        name: "items",
        node: Node::Collection(&V1_ITEMS),
    },
    Field {
        name: "grid",
        node: Node::Blocks(&GRID),
    },
];

/// Version 1 to 2: an item's `name` becomes its `label`, and tags appear.
fn upgrade_v1(document: &mut Value) -> Result<(), String> {
    let Some(content) = document.get_mut("content").and_then(Value::as_object_mut) else {
        return Err("the content is not an object".to_owned());
    };
    if let Some(items) = content.get_mut("items").and_then(Value::as_array_mut) {
        for item in items.iter_mut().filter_map(Value::as_object_mut) {
            if let Some(name) = item.remove("name") {
                item.insert("label".to_owned(), name);
            }
        }
    }
    content.insert("tags".to_owned(), Value::Object(serde_json::Map::new()));
    Ok(())
}

/// The scratch kind, at schema version 2.
pub static SCRATCH: Schema = Schema {
    kind: "scratch",
    version: 2,
    root: ROOT,
    history: &[Past {
        version: 1,
        root: V1_ROOT,
        upgrade: upgrade_v1,
    }],
};

fn refuse(_: &mut Value) -> Result<(), String> {
    Err("no items allowed".to_owned())
}

/// The scratch kind with a migration that always fails, to test how a failure is reported.
pub static SCRATCH_V1_FAILS: Schema = Schema {
    kind: "scratch",
    version: 2,
    root: ROOT,
    history: &[Past {
        version: 1,
        root: V1_ROOT,
        upgrade: refuse,
    }],
};
