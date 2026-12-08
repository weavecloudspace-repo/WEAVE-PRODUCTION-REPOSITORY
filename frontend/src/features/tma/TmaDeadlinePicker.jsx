import { useId } from "react";
import DatePickerField from "../../components/ui/DatePickerField";

export default function TmaDeadlinePicker({ value, onChange, disabled = false, invalid = false }) {
  const id = useId();
  return <DatePickerField id={id} type="datetime-local" value={value}
    aria-label="Choose submission deadline" label="Submission deadline" aria-invalid={invalid}
    onChange={(event) => onChange(event.target.value)} disabled={disabled} defaultTime="17:00" required />;
}
