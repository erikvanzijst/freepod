import { flattenSchema } from '../UserValuesForm'

/** The `immutable_value` refusal, naming the field as the form labels it. */
export function immutableValueMessage(
  detail: string,
  valuesSchemaJson: Record<string, unknown> | null | undefined,
): string {
  const path = /^'([^']+)'/.exec(detail)?.[1]
  if (!path) return detail
  const field = flattenSchema(valuesSchemaJson ?? null).find((f) => f.path === path)
  return `${field?.title || path} was chosen when this app was deployed and cannot be changed.`
}
