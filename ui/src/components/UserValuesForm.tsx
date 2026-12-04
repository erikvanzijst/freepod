import Ajv2020 from 'ajv/dist/2020'
import addFormats from 'ajv-formats'
import {
  Box,
  Checkbox,
  FormControl,
  FormControlLabel,
  FormHelperText,
  MenuItem,
  Stack,
  TextField,
  Typography,
} from '@mui/material'
import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getCnameTarget } from '../api/endpoints'
import { useMyHandle } from './handle/useMyHandle'
import { HostnameField } from './HostnameField'
import { SensitiveVarField } from './SensitiveVarField'
import { isStringList, linesToList } from './stringListField'
import { evaluateConditionals } from './schemaConditionals'
import { ManagedFieldNotice } from './deployment/ManagedFieldNotice'
import { ImmutableFieldTooltip } from './deployment/ImmutableFieldTooltip'

const ajv = new Ajv2020({ allErrors: true, strict: false })
addFormats(ajv)

/**
 * Which channel a property is submitted through.
 *
 * `chart` configures the Helm chart (`user_values_json`); `runtime` becomes an
 * environment variable in the pod (`vars`). Unmarked means `chart`, which is
 * what keeps every existing product's schema working unchanged.
 */
export type FieldTarget = 'chart' | 'runtime'

export interface SchemaField {
  path: string
  name: string
  type: string
  title?: string
  description?: string
  pattern?: string
  minLength?: number
  maxLength?: number
  minimum?: number
  maximum?: number
  default?: unknown
  /** The allowed values, offered as a dropdown. */
  enum?: unknown[]
  /** For an `array`: the type of its items. Only `string` items are editable. */
  itemsType?: string
  required: boolean
  target: FieldTarget
  /** Write-only: read back without its value, so it is never prefilled. */
  sensitive: boolean
  /** Chosen when the deployment is created and kept from then on. */
  immutable: boolean
}

/**
 * Rewrite `vars.KEY: failed constraint "minLength"` for display beneath a
 * labelled field. The wire format is a contract (deployment-vars-api) and is
 * left alone; an unrecognised keyword keeps the server's wording.
 */
export function formatFieldError(error: string, field: SchemaField): string {
  const colon = error.indexOf(':')
  const detail = (colon === -1 ? error : error.slice(colon + 1)).trim()

  const constraint = /failed constraint "([^"]+)"/.exec(detail)?.[1]
  switch (constraint) {
    case 'minLength':
      return field.minLength !== undefined
        ? `Must be at least ${field.minLength} characters`
        : 'Too short'
    case 'maxLength':
      return field.maxLength !== undefined
        ? `Must be at most ${field.maxLength} characters`
        : 'Too long'
    case 'minimum':
      return field.minimum !== undefined ? `Must be at least ${field.minimum}` : 'Too small'
    case 'maximum':
      return field.maximum !== undefined ? `Must be at most ${field.maximum}` : 'Too large'
    case 'pattern':
      return field.description || 'Not in the required format'
    case 'type':
      return `Must be a ${field.type}`
    case 'required':
      return 'Required'
    default:
      return detail || error
  }
}

/** One entry in the vars half of a submission. */
export interface VarSubmission {
  value: string
}

export function flattenSchema(
  schema: Record<string, unknown> | null,
  prefix = '',
  requiredPaths: string[] = [],
): SchemaField[] {
  if (!schema || typeof schema !== 'object') {
    return []
  }

  const fields: SchemaField[] = []
  const properties = schema.properties as Record<string, unknown> | undefined
  const schemaRequired = (schema.required as string[]) || []

  if (!properties) {
    return fields
  }

  for (const [key, value] of Object.entries(properties)) {
    const currentPath = prefix ? `${prefix}.${key}` : key
    const isRequired = schemaRequired.includes(key)

    if (isRequired) {
      requiredPaths.push(currentPath)
    }

    if (typeof value !== 'object' || value === null || Array.isArray(value)) {
      continue
    }

    const propSchema = value as Record<string, unknown>

    // If it has nested properties, it's an object type - recurse
    if (propSchema.properties) {
      fields.push(...flattenSchema(propSchema, currentPath, requiredPaths))
      continue
    }

    // It's a leaf field - add it. The routing markers are only ever read
    // here: the platform accepts `x-caelus-target: runtime` on a top-level
    // scalar and nowhere else, so a nested property is a chart value whatever
    // it claims, and the API rejects the schema that claimed otherwise.
    const target: FieldTarget =
      !prefix && propSchema['x-caelus-target'] === 'runtime' ? 'runtime' : 'chart'
    fields.push({
      target,
      sensitive: target === 'runtime' && propSchema['x-caelus-sensitive'] === true,
      immutable: target === 'chart' && propSchema['x-caelus-immutable'] === true,
      path: currentPath,
      name: (propSchema.title as string) || currentPath,
      type: (propSchema.type as string) || 'string',
      title: propSchema.title as string | undefined,
      description: propSchema.description as string | undefined,
      pattern: propSchema.pattern as string | undefined,
      minLength: propSchema.minLength as number | undefined,
      maxLength: propSchema.maxLength as number | undefined,
      minimum: propSchema.minimum as number | undefined,
      maximum: propSchema.maximum as number | undefined,
      default: propSchema.default,
      enum: Array.isArray(propSchema.enum) ? propSchema.enum : undefined,
      itemsType: (propSchema.items as Record<string, unknown> | undefined)?.type as string | undefined,
      required: requiredPaths.includes(currentPath),
    })
  }

  return fields
}

export function flattenValues(
  defaults: Record<string, unknown> | null,
  prefix = '',
): Record<string, unknown> {
  if (!defaults || typeof defaults !== 'object') {
    return {}
  }

  const result: Record<string, unknown> = {}

  for (const [key, value] of Object.entries(defaults)) {
    const currentPath = prefix ? `${prefix}.${key}` : key

    if (typeof value === 'object' && value !== null && !Array.isArray(value)) {
      Object.assign(result, flattenValues(value as Record<string, unknown>, currentPath))
    } else {
      result[currentPath] = value
    }
  }

  return result
}

export function unflatten(values: Record<string, unknown>): Record<string, unknown> {
  const result: Record<string, unknown> = {}

  for (const [key, value] of Object.entries(values)) {
    const parts = key.split('.')
    let current = result

    for (let i = 0; i < parts.length - 1; i++) {
      const part = parts[i]
      if (!(part in current)) {
        current[part] = {}
      }
      current = current[part] as Record<string, unknown>
    }

    current[parts[parts.length - 1]] = value
  }

  return result
}

type StoredVars = Record<string, { value?: string; sensitive: boolean }> | null | undefined

/**
 * The two payloads a form state submits. The split is by `target` and nothing
 * else, so a property moving between channels is a schema edit and not a UI
 * change.
 */
function splitSubmission(
  fields: SchemaField[],
  formData: Record<string, unknown>,
  initialVars: StoredVars,
  touchedSensitive: Set<string>,
  filledIn: Record<string, unknown> = {},
): { chartData: Record<string, unknown>; vars: Record<string, VarSubmission> } {
  const chartData: Record<string, unknown> = {}
  const vars: Record<string, VarSubmission> = {}

  for (const field of fields) {
    if (field.target !== 'runtime') {
      // An optional value the deployment never set, shown as its default and
      // left alone, is not a change: sending it would release the app.
      if (!field.required && field.path in filledIn && formData[field.path] === filledIn[field.path]) {
        continue
      }
      if (field.path in formData) {
        chartData[field.path] = isStringList(field)
          ? linesToList(formData[field.path])
          : formData[field.path]
      }
      continue
    }

    // An untouched sensitive field submits nothing at all: no entry means
    // no `value`, which keeps the stored secret and is also the only thing
    // that works on a create, where there is no stored value to leave alone.
    if (field.sensitive && !touchedSensitive.has(field.path)) {
      continue
    }
    const raw = formData[field.path]
    const empty = raw === undefined || raw === null || raw === ''
    // A var the user never filled in is not submitted as an empty one --
    // unless the deployment already holds it, where blanking the field is a
    // deliberate clear rather than an omission.
    if (empty && initialVars?.[field.path] === undefined) {
      continue
    }
    // Always a string on the wire, whatever the schema declares: that is
    // what a process environment holds, and the platform coerces it back to
    // the declared type to validate it.
    vars[field.path] = { value: typeof raw === 'boolean' ? String(raw) : String(raw ?? '') }
  }
  return { chartData, vars }
}

const INTEGER_RE = /^[+-]?[0-9]+$/
const NUMBER_RE = /^[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?$/

/** A var's wire string typed as the platform coerces it before validation. */
function coerceVar(value: string, type: string): unknown {
  if (type === 'boolean') return value === 'true' ? true : value === 'false' ? false : value
  if (type === 'integer' && INTEGER_RE.test(value)) return Number(value)
  if (type === 'number' && NUMBER_RE.test(value)) return Number(value)
  return value
}

/** *value* for a string field titled *title*, if the field can hold it. */
function prefillTitled(field: SchemaField, title: string, value: string | undefined): string | undefined {
  if (!value || field.type !== 'string' || field.title?.toLowerCase() !== title) return undefined
  if (field.minLength !== undefined && value.length < field.minLength) return undefined
  if (field.maxLength !== undefined && value.length > field.maxLength) return undefined
  if (field.pattern !== undefined && !new RegExp(field.pattern, 'u').test(value)) return undefined
  return value
}

interface UserValuesFormProps {
  valuesSchemaJson: Record<string, unknown> | null
  initialValuesJson?: Record<string, unknown> | null
  /** The deployment's current vars, for prefilling. Sensitive ones carry no value. */
  initialVars?: Record<string, { value?: string; sensitive: boolean }> | null
  onChange: (userValues: Record<string, unknown> | null) => void
  /**
   * The runtime half of the same submission.
   *
   * Reported separately from `onChange` rather than folded into one payload
   * so that the chart-values contract is unchanged for every caller: a schema
   * that marks nothing runtime never fires this at all.
   */
  onVarsChange?: (vars: Record<string, VarSubmission>) => void
  onHostnameValidationChange?: (valid: boolean) => void
  /** Whether every required field holds a value, so the caller can gate submission. */
  onRequiredFilledChange?: (filled: boolean) => void
  errors?: string[]
  /** The deployment being edited, if any. */
  deploymentId?: string
  /** The hostname label an install dialog starts with, e.g. the app's slug. */
  hostnamePrefill?: string
  /** What an install dialog's "Your name" field starts with: the owner's name. */
  namePrefill?: string
  /** What an install dialog's "Username" field starts with: the owner's handle. */
  usernamePrefill?: string
  readOnly?: boolean
  /** Top-level keys `.freepod.json` manages: shown read-only, with Take over. */
  managedKeys?: string[]
  onTakeOver?: (key: string) => void
  takingOver?: boolean
}

export function UserValuesForm({
  valuesSchemaJson,
  initialValuesJson,
  initialVars,
  onChange,
  onVarsChange,
  onHostnameValidationChange,
  onRequiredFilledChange,
  errors = [],
  deploymentId,
  hostnamePrefill,
  namePrefill,
  usernamePrefill,
  readOnly,
  managedKeys = [],
  onTakeOver,
  takingOver,
}: UserValuesFormProps) {
  const fields = useMemo(() => flattenSchema(valuesSchemaJson), [valuesSchemaJson])
  const initialValues = useMemo(() => flattenValues(initialValuesJson ?? null), [initialValuesJson])
  // Immutable values the deployment holds: shown locked, and always sent back
  // exactly as stored, even while a conditional hides the field.
  const heldFields = useMemo(
    () => fields.filter((field) => field.immutable && field.path in initialValues),
    [fields, initialValues],
  )

  const hasHostnameField = useMemo(
    () => fields.some((f) => f.title?.toLowerCase() === 'hostname'),
    [fields],
  )
  const handleQuery = useMyHandle()
  const cnameTargetQuery = useQuery({
    queryKey: ['cname-target'],
    queryFn: getCnameTarget,
    enabled: hasHostnameField,
    staleTime: 5 * 60 * 1000,
  })

  const [formData, setFormData] = useState<Record<string, unknown>>({})
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  // Errors naming no field this form renders.
  const [unmatchedErrors, setUnmatchedErrors] = useState<string[]>([])
  // Sensitive fields the user has actually typed into. Everything else is
  // submitted with no `value` at all, which is what "leave it unchanged"
  // means on the wire -- an empty string is a real value and would wipe the
  // stored secret.
  const [touchedSensitive, setTouchedSensitive] = useState<Set<string>>(new Set())
  // Editing only: the fields the deployment does not set, as the form filled them in.
  const [filledIn, setFilledIn] = useState<Record<string, unknown>>({})

  // The schema's conditionals, evaluated against what the form holds as one
  // document: chart values and vars together, vars typed as the platform
  // types them. A hidden field keeps its value but submits nothing.
  const conditionals = useMemo(() => {
    const { chartData, vars } = splitSubmission(fields, formData, initialVars, touchedSensitive)
    const types = new Map(fields.map((f) => [f.path, f.type]))
    const document: Record<string, unknown> = unflatten(chartData)
    for (const [key, { value }] of Object.entries(vars)) {
      document[key] = coerceVar(value, types.get(key) ?? 'string')
    }
    return evaluateConditionals(ajv, valuesSchemaJson, document)
  }, [fields, formData, initialVars, touchedSensitive, valuesSchemaJson])

  // Keyed by content, so the field list keeps its identity while typing and
  // only changes when a conditional flips.
  const hiddenKey = [...conditionals.hidden].sort().join('\n')
  const requiredKey = [...conditionals.required].sort().join('\n')
  const shownFields = useMemo(() => {
    const hidden = hiddenKey ? hiddenKey.split('\n') : []
    const required = new Set(requiredKey.split('\n'))
    return fields
      .filter((field) => !hidden.some((h) => field.path === h || field.path.startsWith(`${h}.`)))
      .map((field) => (required.has(field.path) ? { ...field, required: true } : field))
  }, [fields, hiddenKey, requiredKey])

  useEffect(() => {
    const initialData: Record<string, unknown> = {}
    for (const field of fields) {
      if (field.target === 'runtime') {
        // A sensitive var is read back without its value, so there is nothing
        // to prefill and nothing to reveal; the field starts empty and says
        // so. A non-sensitive one prefills from what the deployment holds.
        const current = initialVars?.[field.path]
        if (!field.sensitive && current?.value !== undefined) {
          initialData[field.path] =
            field.type === 'boolean' ? current.value === 'true' : current.value
          continue
        }
      }
      const defaultValue = field.path in initialValues
        ? initialValues[field.path]
        : (prefillTitled(field, 'username', usernamePrefill)
          ?? field.default
          ?? prefillTitled(field, 'your name', namePrefill))
      if (defaultValue !== undefined) {
        if (isStringList(field)) {
          initialData[field.path] = linesToList(defaultValue).join('\n')
        } else if (field.type === 'boolean') {
          initialData[field.path] = Boolean(defaultValue)
        } else {
          initialData[field.path] = defaultValue
        }
      } else if (field.type === 'boolean') {
        initialData[field.path] = false
      }
    }
    setFormData(initialData)
    setFilledIn(
      initialValuesJson
        ? Object.fromEntries(Object.entries(initialData).filter(([path]) => !(path in initialValues)))
        : {},
    )
    setTouchedSensitive(new Set())
  }, [fields, initialValues, initialValuesJson, initialVars, namePrefill, usernamePrefill])

  useEffect(() => {
    if (fields.length === 0) {
      onChange(null)
      onVarsChange?.({})
      return
    }

    const { chartData, vars } = splitSubmission(
      shownFields,
      formData,
      initialVars,
      touchedSensitive,
      filledIn,
    )
    for (const field of heldFields) {
      chartData[field.path] = initialValues[field.path]
    }

    onVarsChange?.(vars)

    const hasValues = Object.values(chartData).some((v) => {
      if (typeof v === 'string') {
        return v !== ''
      }
      if (Array.isArray(v)) {
        return v.length > 0
      }
      return v !== undefined && v !== null
    })
    if (!hasValues) {
      onChange(null)
      return
    }

    onChange(unflatten(chartData))
  }, [formData, fields, shownFields, heldFields, initialValues, initialVars, touchedSensitive, filledIn, onChange, onVarsChange])

  useEffect(() => {
    if (errors.length === 0) {
      // Returns `prev` when already empty: `errors` defaults to a fresh array,
      // so an unconditional set would loop.
      setFieldErrors((prev) => (Object.keys(prev).length > 0 ? {} : prev))
      setUnmatchedErrors((prev) => (prev.length > 0 ? [] : prev))
      return
    }

    const newErrors: Record<string, string> = {}
    const stranded: string[] = []
    // Longest path first: `host` would otherwise claim `hostname`'s error.
    const candidates = [...shownFields].sort((a, b) => b.path.length - a.path.length)
    for (const error of errors) {
      // A required object the user never touched is reported at the object
      // (`user_values_json.admin`); it belongs to the first field inside it.
      const location = error.split(':')[0].replace(/^(user_values_json|vars)\./, '').toLowerCase()
      const field =
        candidates.find((f) => error.toLowerCase().includes(f.path.toLowerCase())) ??
        shownFields.find((f) => f.path.toLowerCase().startsWith(`${location}.`))
      if (field) {
        // First wins: an empty value fails minLength and pattern alike, and the
        // pattern's complaint is the wrong thing to say about nothing.
        newErrors[field.path] ??= formatFieldError(error, field)
      } else {
        stranded.push(error)
      }
    }
    setFieldErrors(newErrors)
    // Tracked, not inferred from an empty `fieldErrors`: typing clears a field
    // error, which would otherwise re-raise it in the banner.
    setUnmatchedErrors(stranded)
  }, [errors, shownFields])

  const requiredFilled = useMemo(
    () =>
      shownFields.every((field) => {
        if (!field.required || field.type === 'boolean') return true
        // Untouched, a stored secret is carried forward rather than cleared.
        if (field.sensitive && initialVars?.[field.path] && !touchedSensitive.has(field.path)) {
          return true
        }
        const value = formData[field.path]
        return value !== undefined && value !== null && value !== ''
      }),
    [shownFields, formData, initialVars, touchedSensitive],
  )

  useEffect(() => {
    onRequiredFilledChange?.(requiredFilled)
  }, [requiredFilled, onRequiredFilledChange])

  const handleChange = (path: string, value: unknown, fieldType: string, sensitive = false) => {
    let processedValue = value

    if (fieldType === 'boolean') {
      processedValue = value === true || value === 'true'
    }

    setFormData((prev) => ({ ...prev, [path]: processedValue }))

    if (sensitive) {
      setTouchedSensitive((prev) => (prev.has(path) ? prev : new Set(prev).add(path)))
    }

    // Clear error when user starts typing
    if (fieldErrors[path]) {
      setFieldErrors((prev) => {
        const next = { ...prev }
        delete next[path]
        return next
      })
    }
  }

  // Options are keyed by index, so a numeric enum submits its number rather
  // than the string a select holds. "Not set" removes the value altogether:
  // an empty string is not one of the options and would fail validation.
  const handleEnumChange = (path: string, options: unknown[], selected: string) => {
    if (selected === '') {
      setFormData((prev) => {
        const next = { ...prev }
        delete next[path]
        return next
      })
      setFieldErrors((prev) => {
        if (!prev[path]) return prev
        const next = { ...prev }
        delete next[path]
        return next
      })
      return
    }
    handleChange(path, options[Number(selected)], 'enum')
  }

  const renderField = (field: SchemaField, readOnly: boolean | undefined) => {
    if (field.title?.toLowerCase() === 'hostname') {
      return (
        <HostnameField
          key={field.path}
          value={typeof formData[field.path] === 'string' ? (formData[field.path] as string) : ''}
          onChange={(hostname) => handleChange(field.path, hostname, 'string')}
          onValidationChange={onHostnameValidationChange}
          suffix={handleQuery.data?.suffix}
          cnameTarget={cnameTargetQuery.data || undefined}
          required={field.required}
          error={fieldErrors[field.path]}
          description={field.description}
          deploymentId={deploymentId}
          defaultPrefix={hostnamePrefill}
          readOnly={readOnly}
        />
      )
    }

    if (field.sensitive) {
      return (
        <SensitiveVarField
          key={field.path}
          label={field.title || field.path}
          description={field.description}
          required={field.required}
          error={fieldErrors[field.path]}
          readOnly={readOnly}
          alreadySet={initialVars?.[field.path] !== undefined}
          touched={touchedSensitive.has(field.path)}
          value={typeof formData[field.path] === 'string' ? (formData[field.path] as string) : ''}
          onChange={(value) => handleChange(field.path, value, 'string', true)}
        />
      )
    }

    if (isStringList(field)) {
      return (
        <FormControl key={field.path} fullWidth error={!!fieldErrors[field.path]}>
          <TextField
            label={field.title || field.path}
            helperText={
              fieldErrors[field.path] ||
              [field.description, 'One per line.'].filter(Boolean).join(' ')
            }
            value={typeof formData[field.path] === 'string' ? formData[field.path] : ''}
            onChange={(e) => handleChange(field.path, e.target.value, field.type)}
            multiline
            minRows={2}
            required={field.required}
            error={!!fieldErrors[field.path]}
            slotProps={{
              htmlInput: { spellCheck: false, style: { fontFamily: 'monospace' } },
              ...(readOnly ? { input: { readOnly: true } } : {}),
            }}
          />
        </FormControl>
      )
    }

    if (field.enum && field.type !== 'boolean') {
      const options = field.enum
      const index = options.findIndex((option) => option === formData[field.path])
      return (
        <FormControl key={field.path} fullWidth error={!!fieldErrors[field.path]}>
          <TextField
            select
            label={field.title || field.path}
            helperText={fieldErrors[field.path] || field.description}
            value={index === -1 ? '' : String(index)}
            onChange={(e) => handleEnumChange(field.path, options, e.target.value)}
            required={field.required}
            error={!!fieldErrors[field.path]}
            disabled={readOnly}
          >
            {!field.required && (
              <MenuItem value="">
                <em>Not set</em>
              </MenuItem>
            )}
            {options.map((option, i) => (
              <MenuItem key={i} value={String(i)}>
                {String(option)}
              </MenuItem>
            ))}
          </TextField>
        </FormControl>
      )
    }

    return (
      <FormControl key={field.path} fullWidth error={!!fieldErrors[field.path]}>
        {field.type === 'boolean' ? (
          <>
            <FormControlLabel
              control={
                <Checkbox
                  checked={formData[field.path] === true}
                  onChange={(e) => handleChange(field.path, e.target.checked, 'boolean')}
                  disabled={readOnly}
                />
              }
              label={field.title || field.path}
            />
            {/* A checkbox has no helperText to carry the error. */}
            {fieldErrors[field.path] ? (
              <FormHelperText>{fieldErrors[field.path]}</FormHelperText>
            ) : (
              field.description && <FormHelperText>{field.description}</FormHelperText>
            )}
          </>
        ) : (
          <TextField
            label={field.title || field.path}
            helperText={fieldErrors[field.path] || field.description}
            value={
              typeof formData[field.path] === 'string' || typeof formData[field.path] === 'number'
                ? formData[field.path]
                : ''
            }
            onChange={(e) => handleChange(field.path, e.target.value, field.type)}
            type={
              field.type === 'integer' || field.type === 'number'
                ? 'number'
                : field.pattern
                  ? 'text'
                  : 'text'
            }
            inputProps={
              field.pattern
                ? { title: field.description || field.title || field.path }
                : undefined
            }
            required={field.required}
            error={!!fieldErrors[field.path]}
            slotProps={readOnly ? { input: { readOnly: true } } : undefined}
          />
        )}
      </FormControl>
    )
  }

  if (fields.length === 0) {
    return null
  }

  return (
    <Stack spacing={2}>
      <Typography variant="body2" color="text.secondary">
        App settings:
      </Typography>
      {unmatchedErrors.length > 0 && (
        <Box sx={{ p: 1, bgcolor: 'error.light', borderRadius: 1 }}>
          {unmatchedErrors.map((error, i) => (
            <Typography key={i} variant="body2" color="error.contrastText">
              {formatFieldError(error, { path: '', name: '', type: 'value', required: false, target: 'chart', sensitive: false, immutable: false })}
            </Typography>
          ))}
        </Box>
      )}
      {shownFields.map((field) => {
        const key = field.path.split('.')[0]
        const managed = managedKeys.includes(key)
        const held = heldFields.some((f) => f.path === field.path)
        const element = renderField(field, readOnly || managed || held)
        if (held) {
          return (
            <ImmutableFieldTooltip key={`immutable-${field.path}`} label={field.title || field.path}>
              {element}
            </ImmutableFieldTooltip>
          )
        }
        // Take over unlocks a whole top-level key, so it is offered on the
        // key's first field that taking over would make editable.
        const firstEditable = shownFields.find(
          (f) => f.path.split('.')[0] === key && !heldFields.some((h) => h.path === f.path),
        )
        if (!managed || firstEditable?.path !== field.path) return element
        const label = (valuesSchemaJson?.properties as Record<string, { title?: string }> | undefined)?.[key]?.title ?? key
        return (
          <Stack key={`managed-${field.path}`} spacing={1}>
            <ManagedFieldNotice label={label} takingOver={takingOver} onTakeOver={onTakeOver && (() => onTakeOver(key))} />
            {element}
          </Stack>
        )
      })}
    </Stack>
  )
}

/**
 * Root keywords that may relate a chart value to a var. The platform leaves
 * them out of the chart projection and checks them against chart values and
 * vars together, so they are left to the server here.
 */
const DOCUMENT_KEYWORDS = new Set([
  'allOf',
  'anyOf',
  'oneOf',
  'not',
  'if',
  'then',
  'else',
  'dependentRequired',
  'dependentSchemas',
  'dependencies',
])

/**
 * The chart half of a schema: the same partition the platform derives.
 *
 * Chart values are validated against this rather than against the whole
 * schema, because a runtime property is submitted through `vars` and never
 * appears in `user_values_json` — so a schema that *requires* one would
 * otherwise fail validation here and block a launch that the platform would
 * have accepted.
 */
function chartProjection(
  valuesSchemaJson: Record<string, unknown> | null,
): Record<string, unknown> | null {
  if (!valuesSchemaJson) {
    return null
  }
  const root = Object.fromEntries(
    Object.entries(valuesSchemaJson).filter(([key]) => !DOCUMENT_KEYWORDS.has(key)),
  )
  const properties = root.properties as Record<string, unknown> | undefined
  if (!properties) {
    return root
  }
  const isRuntime = (key: string) => {
    const prop = properties[key] as Record<string, unknown> | undefined
    return prop?.['x-caelus-target'] === 'runtime'
  }
  const required = (root.required as string[] | undefined) ?? []
  return {
    ...root,
    properties: Object.fromEntries(
      Object.entries(properties).filter(([key]) => !isRuntime(key)),
    ),
    required: required.filter((key) => !isRuntime(key)),
  }
}

export function validateUserValues(
  valuesSchemaJson: Record<string, unknown> | null,
  userValues: Record<string, unknown> | null,
): string[] {
  if (!valuesSchemaJson || !userValues) {
    return []
  }

  const validate = ajv.compile(chartProjection(valuesSchemaJson)!)
  const valid = validate(userValues)

  if (valid) {
    return []
  }

  // The server's wording (`user_values_json.admin.name: failed constraint
  // "minLength"`), so field matching and formatFieldError handle both sources
  // alike. AJV reports `required` against the parent object.
  return (validate.errors || []).map((err) => {
    const segments = err.instancePath.split('/').filter(Boolean)
    if (err.keyword === 'required') {
      segments.push(String((err.params as { missingProperty: string }).missingProperty))
    }
    return `${['user_values_json', ...segments].join('.')}: failed constraint "${err.keyword}"`
  })
}
