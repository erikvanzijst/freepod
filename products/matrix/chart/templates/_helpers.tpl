{{- define "matrix.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "matrix.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "matrix.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "matrix.labels" -}}
helm.sh/chart: {{ include "matrix.chart" . }}
app.kubernetes.io/name: {{ include "matrix.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "matrix.selectorLabels" -}}
app.kubernetes.io/name: {{ include "matrix.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/* Existing servers have their data on a claim with this name. */}}
{{- define "matrix.claimName" -}}
{{- printf "data-%s-0" (include "matrix.fullname" .) -}}
{{- end -}}

{{- define "matrix.registrationSecretName" -}}
{{- printf "%s-registration" (include "matrix.fullname" .) -}}
{{- end -}}

{{- define "matrix.elementWeb.fullname" -}}
{{- printf "%s-element-web" (include "matrix.fullname" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "matrix.elementWeb.selectorLabels" -}}
app.kubernetes.io/name: element-web
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "matrix.elementWeb.labels" -}}
helm.sh/chart: {{ include "matrix.chart" . }}
{{ include "matrix.elementWeb.selectorLabels" . }}
app.kubernetes.io/version: {{ .Values.elementWeb.image.tag | quote }}
app.kubernetes.io/part-of: {{ include "matrix.name" . }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "matrix.podLabels" -}}
{{- with .Values.caelus.releaseId -}}
caelus.dev/release-id: {{ . | quote }}
{{- end -}}
{{- end -}}

{{/*
Non-empty when the deployment signs people in with Freepod: `auth.enabled` with
`auth.protocol: oidc`, the only protocol this chart speaks.
*/}}
{{- define "matrix.sso" -}}
{{- if and .Values.auth.enabled (eq (.Values.auth.protocol | default "header") "oidc") -}}true{{- end -}}
{{- end -}}

{{/*
Fails the render when SSO is on without what it needs: the access list, since
Tuwunel creates an account for whoever the provider admits, and the
reconciler's OIDC client.
*/}}
{{- define "matrix.ssoRequired" -}}
{{- if include "matrix.sso" . -}}
{{- if ne (.Values.auth.access | default "anyone") "listed" -}}
{{- fail "matrix: auth.protocol oidc needs auth.access listed, because Tuwunel creates an account for whoever the provider admits" -}}
{{- end -}}
{{- $oidc := .Values.caelus.oidc | default dict -}}
{{- $_ := required "matrix: auth.enabled with auth.protocol oidc needs caelus.oidc.issuer, which the Caelus reconciler injects" $oidc.issuer -}}
{{- $_ = required "matrix: auth.enabled with auth.protocol oidc needs caelus.oidc.clientId, which the Caelus reconciler injects" $oidc.clientId -}}
{{- $_ = required "matrix: auth.enabled with auth.protocol oidc needs caelus.oidc.secretName, which the Caelus reconciler injects" $oidc.secretName -}}
{{- end -}}
{{- end -}}

{{/*
Fails an upgrade that switches sign-in. Accounts made through Freepod have no
password, and with SSO on no password signs in, so neither set of accounts can
sign in under the other mode. A release's mode is whether its Deployment
configures the Freepod identity provider. lookup is empty under `helm
template`, where the check does nothing.
*/}}
{{- define "matrix.modeUnchanged" -}}
{{- $deployment := lookup "apps/v1" "Deployment" .Release.Namespace (include "matrix.fullname" .) -}}
{{- if $deployment -}}
{{- $wasSso := false -}}
{{- range $deployment.spec.template.spec.containers -}}
{{- range .env -}}
{{- if eq .name "TUWUNEL_IDENTITY_PROVIDER__FREEPOD__CLIENT_ID" -}}{{- $wasSso = true -}}{{- end -}}
{{- end -}}
{{- end -}}
{{- $isSso := not (empty (include "matrix.sso" .)) -}}
{{- if and $wasSso (not $isSso) -}}
{{- fail "matrix: this homeserver was installed with Sign in with Freepod, which cannot be turned off: its accounts have no passwords" -}}
{{- else if and $isSso (not $wasSso) -}}
{{- fail "matrix: this homeserver was installed with its own accounts, so Sign in with Freepod cannot be turned on: they could not sign in with it" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "matrix.ssoCallbackUrl" -}}
{{- printf "https://%s/_tuwunel/sso/callback/freepod" .Values.serverName -}}
{{- end -}}

{{/*
Non-empty when Element Web serves Freepod's skin for Tuwunel's sign-in and
account pages, at the stylesheet path they all link.
*/}}
{{- define "matrix.accountCss.enabled" -}}
{{- if and .Values.elementWeb.enabled (include "matrix.sso" .) -}}true{{- end -}}
{{- end -}}

{{/*
Tuwunel's own stylesheet for those pages, from the release in values.yaml's
image.tag, followed by Freepod's layer, with fonts from the login host.
*/}}
{{- define "matrix.accountCss" -}}
{{ .Files.Get "files/tuwunel-account.css" }}
{{ .Files.Get "files/freepod-account.css" | replace "@ISSUER@" (trimSuffix "/" .Values.caelus.oidc.issuer) }}
{{- end -}}
