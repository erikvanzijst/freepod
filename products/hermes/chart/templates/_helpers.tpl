{{- define "hermes.labels" -}}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: hermes
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | quote }}
{{- end -}}

{{/* Stable: used in the Deployment's immutable selector and the Services. */}}
{{- define "hermes.selectorLabels" -}}
app.kubernetes.io/name: hermes
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "hermes.podLabels" -}}
{{- with .Values.caelus.releaseId -}}
caelus.dev/release-id: {{ . | quote }}
{{- end -}}
{{- end -}}

{{- define "hermes.image" -}}
{{- printf "%s:%s" .Values.image.repository (required "image.tag is required" .Values.image.tag) -}}
{{- end -}}

{{/*
Sign in with Freepod over OIDC is the only way into the Webapp, so the
template must turn it on; a deployment that turns it off would serve nothing.
*/}}
{{- define "hermes.requireAuth" -}}
{{- if not (and .Values.auth.enabled (eq (toString .Values.auth.protocol) "oidc")) -}}
{{- fail "hermes: auth.enabled must be true and auth.protocol oidc (template system values)" -}}
{{- end -}}
{{- end -}}

{{- define "hermes.publicUrl" -}}
{{- with .Values.caelus.ingress.host -}}
{{- printf "https://%s" . -}}
{{- end -}}
{{- end -}}

{{- /*
The app container's resources. Under a RuntimeClass the sandbox's own CPU and
memory are added to its requests and to any CPU or memory limit, so they are
reserved, and billed, as part of the app.
*/}}
{{- define "hermes.resources" -}}
{{- $resources := deepCopy (.Values.resources | default dict) -}}
{{- if and .Values.runtimeClassName .Values.sandbox -}}
{{- $requests := get $resources "requests" | default dict -}}
{{- $_ := set $requests "cpu" (include "hermes.addCpu" (list (get $requests "cpu" | default "0") .Values.sandbox.cpu)) -}}
{{- $_ := set $requests "memory" (include "hermes.addMemory" (list (get $requests "memory" | default "0") .Values.sandbox.memory)) -}}
{{- $_ := set $resources "requests" $requests -}}
{{- $limits := get $resources "limits" | default dict -}}
{{- if hasKey $limits "cpu" -}}
{{- $_ := set $limits "cpu" (include "hermes.addCpu" (list $limits.cpu .Values.sandbox.cpu)) -}}
{{- end -}}
{{- if hasKey $limits "memory" -}}
{{- $_ := set $limits "memory" (include "hermes.addMemory" (list $limits.memory .Values.sandbox.memory)) -}}
{{- end -}}
{{- end -}}
{{- toYaml $resources -}}
{{- end -}}

{{- define "hermes.addCpu" -}}
{{- printf "%.0fm" (addf (include "hermes.millicores" (index . 0) | float64) (include "hermes.millicores" (index . 1) | float64)) -}}
{{- end -}}

{{- define "hermes.addMemory" -}}
{{- $bytes := addf (include "hermes.bytes" (index . 0) | float64) (include "hermes.bytes" (index . 1) | float64) -}}
{{- if eq (mod (int64 $bytes) 1048576) 0 -}}
{{- printf "%dMi" (div (int64 $bytes) 1048576) -}}
{{- else -}}
{{- printf "%.0f" $bytes -}}
{{- end -}}
{{- end -}}

{{- define "hermes.millicores" -}}
{{- $quantity := toString . -}}
{{- if hasSuffix "m" $quantity -}}
{{- trimSuffix "m" $quantity | float64 -}}
{{- else -}}
{{- mulf (float64 $quantity) 1000 -}}
{{- end -}}
{{- end -}}

{{- define "hermes.bytes" -}}
{{- $quantity := toString . -}}
{{- $bytes := "" -}}
{{- range $suffix, $factor := dict "Ki" 1024 "Mi" 1048576 "Gi" 1073741824 "Ti" 1099511627776 "k" 1000 "M" 1000000 "G" 1000000000 "T" 1000000000000 -}}
{{- if and (eq $bytes "") (hasSuffix $suffix $quantity) -}}
{{- $bytes = mulf (trimSuffix $suffix $quantity | float64) (float64 $factor) | toString -}}
{{- end -}}
{{- end -}}
{{- if eq $bytes "" -}}
{{- $bytes = float64 $quantity | toString -}}
{{- end -}}
{{- $bytes -}}
{{- end -}}
