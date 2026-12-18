import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { listDirectory, type FsEntry } from "./api";
import type { Translation } from "./i18n";

interface Properties {
  copy: Translation;
  initialPath: string;
  onSelect: (path: string) => void;
  onClose: () => void;
}

export default function DirectoryPickerDialog({ copy, initialPath, onSelect, onClose }: Properties) {
  const [path, setPath] = useState(initialPath.trim());
  const dialog = useRef<HTMLDivElement>(null);
  const picker = copy.pathPicker;
  const listing = useQuery({ queryKey: ["fs-list", path], queryFn: () => listDirectory(path), retry: false });

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    dialog.current?.focus();
    return () => previous?.focus();
  }, []);

  function handleKeyDown(event: React.KeyboardEvent) {
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    } else if (event.key === "Tab") {
      const buttons = [...dialog.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []];
      if (buttons.length === 0) { event.preventDefault(); return; }
      const first = buttons[0];
      const last = buttons.at(-1);
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault(); first.focus();
      }
    }
  }

  function choose(entry: FsEntry) {
    if (entry.kind === "dir") setPath(entry.path);
    else onSelect(entry.path);
  }

  let current = "";
  const segments = (listing.data?.path ?? path).split("/").filter(Boolean).map((name) => {
    current += `/${name}`;
    return { name, path: current };
  });

  return createPortal(
    <div className="directory-dialog-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div ref={dialog} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="directory-dialog-title" className="directory-dialog" onKeyDown={handleKeyDown}>
        <header className="directory-dialog-header">
          <h2 id="directory-dialog-title">{picker.browse}</h2>
          <button type="button" className="directory-dialog-close" aria-label={picker.cancel} onClick={onClose}>×</button>
        </header>
        <div className="directory-dialog-navigation">
          <button type="button" className="secondary" onClick={() => { setPath(listing.data?.parent ?? path); }} disabled={!listing.data?.parent}>{picker.up}</button>
          <nav aria-label={picker.location} className="directory-dialog-breadcrumb">
            <button type="button" onClick={() => { setPath("/"); }}>{picker.root}</button>
            {segments.map((segment) => <button type="button" key={segment.path} onClick={() => { setPath(segment.path); }}>{segment.name}</button>)}
          </nav>
        </div>
        <div className="directory-dialog-content">
          {listing.isPending && <p role="status">{picker.loading}</p>}
          {listing.error && <p role="alert" className="directory-dialog-error">{(listing.error).message}</p>}
          {listing.data && listing.data.entries.length === 0 && <p>{picker.empty}</p>}
          <ul aria-label={picker.browse} className="directory-dialog-list">
            {(listing.data?.entries ?? []).map((entry) => <li key={entry.path}>
              <button type="button" onClick={() => { choose(entry); }}><span aria-hidden="true">{entry.kind === "dir" ? "📁" : "🧩"}</span><span>{entry.name}</span>{entry.has_fieldmap && <small>{picker.hasFieldmap}</small>}</button>
            </li>)}
          </ul>
          {listing.data?.truncated && <p>{picker.truncated}</p>}
        </div>
        <footer className="directory-dialog-footer">
          <button type="button" className="secondary" onClick={onClose}>{picker.cancel}</button>
          <button type="button" disabled={!listing.data || listing.isFetching} onClick={() => { if (listing.data) onSelect(listing.data.path); }}>{picker.choose}</button>
        </footer>
      </div>
    </div>, document.body,
  );
}
