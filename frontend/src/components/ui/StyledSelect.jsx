import SearchableSelect from "./SearchableSelect";

// Non-searchable by default for the small, finite choices previously rendered
// as native selects. Use the same menu and theme as Weave's searchable fields.
export default function StyledSelect({
  id,
  className,
  "aria-label": ariaLabel,
  searchable = false,
  buttonClassName,
  ...props
}) {
  return (
    <SearchableSelect
      {...props}
      id={id}
      ariaLabel={ariaLabel}
      className={className}
      buttonClassName={buttonClassName}
      searchable={searchable}
      validateRequired
    />
  );
}
