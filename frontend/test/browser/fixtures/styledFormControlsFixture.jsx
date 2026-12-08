import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import Modal from "../../../src/components/ui/Modal";
import StyledSelect from "../../../src/components/ui/StyledSelect";
import TmaDeadlinePicker from "../../../src/features/tma/TmaDeadlinePicker";
import "../../../src/index.css";

const options = [
  { value: "", label: "Choose school" },
  { value: "a", label: "Alpha" },
  { value: "b", label: "Blocked", disabled: true },
  { value: "c", label: "Cedar" },
];

export function Fixture() {
  const [value, setValue] = useState("");
  const [output, setOutput] = useState("");
  const [open, setOpen] = useState(false);
  const [deadline, setDeadline] = useState("2026-12-08T17:00");
  return (
    <main className="mx-auto w-full max-w-xl space-y-4 p-6" data-tenant-branding-scope="true">
      <form className="space-y-4" onSubmit={(event) => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        setOutput(values.get("school"));
      }}>
        <label htmlFor="school">School</label>
        <StyledSelect id="school" name="school" value={value} onChange={setValue} required options={options} />
        <label htmlFor="feedback">Feedback</label>
        <textarea id="feedback" />
        <StyledSelect aria-label="Disabled choice" disabled options={options} />
        <button type="submit">Save</button>
        <output>{output}</output>
      </form>
      <button type="button" onClick={() => setOpen(true)}>Open modal</button>
      <Modal open={open} onClose={() => setOpen(false)} title="Configure calendar">
        <TmaDeadlinePicker value={deadline} onChange={setDeadline} />
      </Modal>
    </main>
  );
}

if (window.matchMedia("(prefers-color-scheme: dark)").matches) {
  document.documentElement.dataset.theme = "dark";
}
createRoot(document.getElementById("root")).render(<StrictMode><Fixture /></StrictMode>);
