import { useId, useRef, useState, type ChangeEvent, type DragEvent, type KeyboardEvent } from "react";
import { UploadCloud } from "lucide-react";
import { cn } from "../../components/ui";
import { ACCEPT_ATTRIBUTE, DEFAULT_MAX_UPLOAD_MB } from "./helpers";

export interface UploadDropzoneProps {
  maxUploadMb?: number;
  onFiles: (files: File[]) => void;
}

/**
 * Dropzone: click, keyboard (Enter/Space) or drag & drop adds files to the
 * local selection list. It never uploads by itself.
 */
export function UploadDropzone({ maxUploadMb = DEFAULT_MAX_UPLOAD_MB, onFiles }: UploadDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragActive, setDragActive] = useState(false);
  const hintId = useId();

  const openPicker = () => {
    inputRef.current?.click();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openPicker();
    }
  };

  const handleChange = (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (files.length > 0) onFiles(files);
  };

  const handleDragEnter = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragActive(true);
  };

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    setDragActive(true);
  };

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    const next = event.relatedTarget as Node | null;
    if (!next || !event.currentTarget.contains(next)) setDragActive(false);
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragActive(false);
    const files = Array.from(event.dataTransfer?.files ?? []);
    if (files.length > 0) onFiles(files);
  };

  return (
    <div
      data-testid="upload-dropzone"
      role="button"
      tabIndex={0}
      aria-label="Choose files to upload"
      aria-describedby={hintId}
      onClick={openPicker}
      onKeyDown={handleKeyDown}
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn(
        "flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors duration-150 focus-ring",
        dragActive
          ? "border-accent bg-accent-soft"
          : "border-border bg-raised/40 hover:border-control hover:bg-raised/70",
      )}
    >
      <span
        aria-hidden="true"
        className="inline-flex h-11 w-11 items-center justify-center rounded-full bg-accent-soft text-accent"
      >
        <UploadCloud className="h-5 w-5" />
      </span>
      <p className="mt-3 text-sm font-medium text-text">
        Drop files here, or{" "}
        <span className="text-accent underline underline-offset-4">choose files from your computer</span>
      </p>
      <p id={hintId} className="mt-1.5 text-xs leading-5 text-muted">
        PDF, PNG, JPG, TIFF, XLSX, XLS or CSV · Up to {maxUploadMb} MB per file
      </p>
      <input
        ref={inputRef}
        data-testid="file-input"
        type="file"
        multiple
        accept={ACCEPT_ATTRIBUTE}
        tabIndex={-1}
        aria-hidden="true"
        className="sr-only"
        onClick={(event) => event.stopPropagation()}
        onChange={handleChange}
      />
    </div>
  );
}
