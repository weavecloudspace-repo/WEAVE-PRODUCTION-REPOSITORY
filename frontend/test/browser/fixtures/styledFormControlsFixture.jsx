import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import WorkspaceSearch from "../../../src/components/layout/WorkspaceSearch";
import PhoneNumberInput from "../../../src/components/ui/PhoneNumberInput";
import GeofenceMapPicker from "../../../src/features/attendance/components/GeofenceMapPicker";
import Input from "../../../src/components/ui/Input";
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
  const [phone, setPhone] = useState("");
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
      <Input label="Date range" type="date" defaultValue="2024-02-28" min="2024-02-28" max="2024-03-31" />
      <Input label="Disabled calendar" type="date" disabled />
      <form onSubmit={(event) => {
        event.preventDefault();
        setOutput(new FormData(event.currentTarget).get("effective"));
      }}>
        <Input label="Effective" type="date" required name="effective" />
        <button type="submit">Save date</button>
      </form>
      <Input label="Opening time" type="time" defaultValue="08:00" />
      <button type="button" onClick={() => setOpen(true)}>Open modal</button>
      <MemoryRouter><WorkspaceSearch role="admin" /></MemoryRouter>
      <PhoneNumberInput aria-label="Contact phone" name="phone" fixedCountryCode value={phone}
        onChange={(event) => setPhone(event.target.value)} />
      <div aria-label="Chat composer" className="rounded-2xl border border-border focus-within:ring-2 focus-within:ring-primary">
        <textarea data-field-inset aria-label="Chat message" className="bg-transparent outline-none" />
      </div>
      <GeofenceMapPicker latitude={6.52} longitude={3.38} radiusM={100} onChange={() => {}} />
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
