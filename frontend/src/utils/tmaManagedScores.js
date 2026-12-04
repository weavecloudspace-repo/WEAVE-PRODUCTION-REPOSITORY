export const isTmaManaged = (componentScore) =>
  componentScore?.is_tma_managed === true;

export const tmaManagedComponentIds = (result) =>
  new Set((result?.components || [])
    .filter(isTmaManaged)
    .map((part) => part.assessment_component_id));
