// SPDX-License-Identifier: AGPL-3.0-or-later
import "./CommentThread.css";

import { type KeyboardEvent, useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import { Avatar } from "./Avatar.js";
import { Button } from "./Button.js";
import { Icon } from "./Icon.js";

export interface Person {
  id: string;
  name: string;
}

export interface Comment {
  id: string;
  author: Person;
  /** When, as shown: "2 h ago"; `exactTime` is its tooltip (design-system.md, "Writing"). */
  time: string;
  exactTime: string;
  /** Plain text, shown as text: never inserted as HTML. */
  body: string;
}

export interface CommentThreadLabels {
  thread: string;
  reply: string;
  send: string;
  resolve: string;
  resolved: string;
  mentions: string;
}

export interface CommentThreadProps {
  comments: readonly Comment[];
  resolved: boolean;
  /** Who can be mentioned with `@`. */
  people: readonly Person[];
  onReply: (text: string, mentioned: string[]) => void;
  onResolve: () => void;
  labels: CommentThreadLabels;
}

export interface CommentMarkerProps {
  /** The number of comments at this place. */
  count: number;
  /** The marker's name, for example "3 comments on cell B4". */
  label: string;
  onOpen: () => void;
}

/** The mark where a thread is anchored; it opens the thread. */
export function CommentMarker({ count, label, onOpen }: CommentMarkerProps) {
  return (
    <button type="button" className="dl-comment-marker" aria-label={label} onClick={onOpen}>
      <Icon name="comments" />
      <span aria-hidden="true">{count}</span>
    </button>
  );
}

/** The person typing after an `@` at the cursor, if any. */
export function mentionAt(text: string, cursor: number): { start: number; query: string } | null {
  const before = text.slice(0, cursor);
  const match = /(?:^|\s)@([^\s@]*)$/u.exec(before);
  if (match === null) {
    return null;
  }
  const query = match[1] ?? "";
  return { start: cursor - query.length - 1, query };
}

/** A thread of comments with a reply box, mentions and resolve (design-system.md, "Comment
 * thread"). */
export function CommentThread({
  comments,
  resolved,
  people,
  onReply,
  onResolve,
  labels,
}: CommentThreadProps) {
  const id = useId();
  const box = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState("");
  const [mentioned, setMentioned] = useState<Person[]>([]);
  const [mention, setMention] = useState<{ start: number; query: string } | null>(null);
  const [active, setActive] = useState(0);
  // Resolve removes the reply area and its own button: focus goes to the line that says so.
  const resolvedLine = useRef<HTMLParagraphElement>(null);
  const resolving = useRef(false);
  useEffect(() => {
    if (resolved && resolving.current) {
      resolving.current = false;
      resolvedLine.current?.focus();
    }
  }, [resolved]);
  const cursorAfter = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (cursorAfter.current !== null) {
      box.current?.setSelectionRange(cursorAfter.current, cursorAfter.current);
      cursorAfter.current = null;
    }
  }, [text]);
  const matches =
    mention === null
      ? []
      : people
          .filter((person) => person.name.toLowerCase().includes(mention.query.toLowerCase()))
          .slice(0, 8);
  const open = mention !== null && matches.length > 0;
  const current = matches[Math.min(active, matches.length - 1)];

  const changed = (value: string, cursor: number) => {
    setText(value);
    setMention(mentionAt(value, cursor));
    setActive(0);
  };
  const insert = (person: Person) => {
    if (mention === null) {
      return;
    }
    const end = mention.start + 1 + mention.query.length;
    const next = `${text.slice(0, mention.start)}@${person.name} ${text.slice(end)}`;
    setText(next);
    setMentioned((before) =>
      before.some((each) => each.id === person.id) ? before : [...before, person],
    );
    setMention(null);
    // The cursor goes after the inserted name, once the new text is in the box.
    cursorAfter.current = mention.start + person.name.length + 2;
  };
  const send = () => {
    const body = text.trim();
    if (body === "") {
      return;
    }
    // A mention counts only while its name is still in the text.
    onReply(
      body,
      mentioned.filter((person) => body.includes(`@${person.name}`)).map((person) => person.id),
    );
    setText("");
    setMentioned([]);
  };
  const keys = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (open) {
      const moves: Record<string, number> = {
        ArrowDown: Math.min(active + 1, matches.length - 1),
        ArrowUp: Math.max(active - 1, 0),
      };
      const move = moves[event.key];
      if (move !== undefined) {
        event.preventDefault();
        setActive(move);
        return;
      }
      if ((event.key === "Enter" || event.key === "Tab") && current !== undefined) {
        event.preventDefault();
        insert(current);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        setMention(null);
        return;
      }
    }
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      send();
    }
  };

  return (
    <section aria-label={labels.thread} className="dl-thread">
      <ol className="dl-thread__comments">
        {comments.map((comment) => (
          <li key={comment.id} className="dl-thread__comment">
            <Avatar id={comment.author.id} name={comment.author.name} />
            <div className="dl-thread__content">
              <p className="dl-thread__meta">
                <span className="dl-thread__author">{comment.author.name}</span>
                <time title={comment.exactTime} dateTime={comment.exactTime}>
                  {comment.time}
                </time>
              </p>
              <p className="dl-thread__body">{comment.body}</p>
            </div>
          </li>
        ))}
      </ol>
      {resolved ? (
        <p ref={resolvedLine} tabIndex={-1} className="dl-thread__resolved">
          <Icon name="resolve" />
          {labels.resolved}
        </p>
      ) : (
        <div className="dl-thread__reply">
          <label htmlFor={`${id}-reply`} className="dl-visually-hidden">
            {labels.reply}
          </label>
          <textarea
            ref={box}
            id={`${id}-reply`}
            className="dl-thread__box"
            rows={2}
            placeholder={labels.reply}
            value={text}
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={open}
            aria-controls={`${id}-people`}
            aria-activedescendant={
              open && current !== undefined ? `${id}-person-${current.id}` : undefined
            }
            onChange={(event) => {
              changed(event.target.value, event.target.selectionStart);
            }}
            onKeyDown={keys}
          />
          <div
            id={`${id}-people`}
            role="listbox"
            aria-label={labels.mentions}
            hidden={!open}
            className="dl-thread__people"
          >
            {matches.map((person) => (
              <div
                key={person.id}
                id={`${id}-person-${person.id}`}
                role="option"
                tabIndex={-1}
                aria-selected={person.id === current?.id}
                className="dl-thread__person"
                onMouseDown={(event) => {
                  event.preventDefault();
                  insert(person);
                }}
              >
                <Icon name="mention" />
                {person.name}
              </div>
            ))}
          </div>
          <div className="dl-thread__actions">
            <Button
              icon="resolve"
              onClick={() => {
                resolving.current = true;
                onResolve();
              }}
            >
              {labels.resolve}
            </Button>
            <Button variant="primary" onClick={send} disabled={text.trim() === ""}>
              {labels.send}
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
