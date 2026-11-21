// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import { Presence } from "../src/Avatar.js";
import { Banner } from "../src/Banner.js";
import { Button, IconButton } from "../src/Button.js";
import { Card } from "../src/Card.js";
import { EmptyState } from "../src/EmptyState.js";
import { Progress } from "../src/Progress.js";
import { Skeleton } from "../src/Skeleton.js";
import { Spinner } from "../src/Spinner.js";
import { Badge, type Status, StatusChip } from "../src/StatusChip.js";
import { type ToastMessage, ToastRegion } from "../src/Toast.js";
import { Section } from "./Gallery.js";

const NOTHING = () => undefined;
const STATUSES: [Status, string][] = [
  ["draft", "Draft"],
  ["published", "Published"],
  ["running", "Running"],
  ["queued", "Queued"],
  ["succeeded", "Succeeded"],
  ["failed", "Failed"],
  ["stale", "Stale"],
  ["stopped", "Stopped"],
];
const PEOPLE = [
  "Ada Lovelace",
  "Alan Turing",
  "Grace Hopper",
  "Katherine Johnson",
  "Edsger Dijkstra",
  "Barbara Liskov",
].map((name, index) => ({ id: `person-${String(index)}`, name }));
const TOASTS: ToastMessage[] = [
  { id: "published", kind: "success", text: "Dashboard published." },
  {
    id: "deleted",
    kind: "info",
    text: "Folder deleted.",
    action: { label: "Undo", onClick: NOTHING },
  },
  {
    id: "failed",
    kind: "error",
    text: "The refresh of Sales failed: the source refused the connection.",
  },
];

export function Feedback() {
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  return (
    <>
      <Section title="Toast">
        <div className="gallery__row">
          <Button
            onClick={() => {
              setToasts(TOASTS);
            }}
          >
            Show toasts
          </Button>
        </div>
        <ToastRegion
          label="Notifications"
          dismissLabel="Dismiss"
          toasts={toasts}
          onDismiss={(id) => {
            setToasts((before) => before.filter((toast) => toast.id !== id));
          }}
        />
      </Section>
      <Section title="Banner">
        <Banner kind="info" action={<Button>Review changes</Button>}>
          This dashboard has unpublished changes.
        </Banner>
        <Banner kind="warning">
          You are offline: changes are kept on this device and sent when you reconnect.
        </Banner>
        <Banner kind="danger">
          You can only read this notebook: its owner removed your edit access.
        </Banner>
      </Section>
      <Section title="Status chip and badge">
        <div className="gallery__row">
          {STATUSES.map(([status, label]) => (
            <StatusChip key={status} status={status} label={label} />
          ))}
        </div>
        <div className="gallery__row">
          <Badge>3</Badge>
          <Badge label="12 unread notifications">12</Badge>
        </div>
      </Section>
      <Section title="Avatar and presence">
        <div className="gallery__row">
          <Presence label="Two people here" people={PEOPLE.slice(0, 2)} moreLabel={() => ""} />
          <Presence
            label="Six people here"
            people={PEOPLE}
            moreLabel={(count, names) => `${String(count)} more: ${names.join(", ")}`}
          />
        </div>
      </Section>
      <Section title="Progress, spinner and skeleton">
        <div className="gallery__row">
          <div className="gallery__column">
            <Progress label="Uploading sales.csv" value={42} text="42 %" />
            <Progress
              label="Importing"
              value={3}
              max={10}
              text="3 of 10 files"
              onCancel={NOTHING}
              cancelLabel="Cancel the import"
            />
            <Progress
              label="Refreshing Sales"
              onCancel={NOTHING}
              cancelLabel="Cancel the refresh"
            />
            <Spinner label="Loading" />
          </div>
          <div className="gallery__column">
            <Skeleton label="Loading the description" lines={3} />
            <Skeleton shape="block" label="Loading the chart" />
            <Skeleton shape="circle" label="Loading the avatar" />
          </div>
        </div>
      </Section>
      <Section title="Empty state and card">
        <div className="gallery__row">
          <div className="gallery__wide">
            <Card title="Sales by region" actions={<IconButton icon="more" label="Card actions" />}>
              <p style={{ margin: 0 }}>A visual, a cell or a summary sits here.</p>
            </Card>
          </div>
          <div className="gallery__wide">
            <Card>
              <EmptyState
                icon="folder"
                message="This folder holds dashboards, sheets and notebooks. Create the first one."
                action={{ label: "New dashboard", icon: "new", onClick: NOTHING }}
              />
            </Card>
          </div>
        </div>
      </Section>
    </>
  );
}
