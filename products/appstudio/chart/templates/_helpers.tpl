{{- define "appstudio.labels" -}}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: appstudio
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | quote }}
{{- end -}}

{{/* Stable: used in the StatefulSet's immutable selector and the Service. */}}
{{- define "appstudio.selectorLabels" -}}
app.kubernetes.io/name: appstudio
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/* preview-<first label>.<rest>, or empty when there is no preview. */}}
{{- define "appstudio.previewHost" -}}
{{- $ingress := .Values.caelus.ingress -}}
{{- if and .Values.preview.enabled $ingress.enabled $ingress.tls.wildcard $ingress.host -}}
{{- $parts := splitn "." 2 $ingress.host -}}
{{- printf "preview-%s.%s" $parts._0 $parts._1 -}}
{{- end -}}
{{- end -}}

{{/*
Every header the platform's app authentication owns on the way to the app.
Mirrors identityHeaders in daemons/app-auth/request.go.
*/}}
{{- define "appstudio.identityHeaders" -}}
["X-Freepod-User","X-Freepod-Email","X-Freepod-Name","X-Freepod-Jwt","Remote-User","X-Forwarded-User","X-Forwarded-Email","X-Freepod-Username","X-Forwarded-Preferred-Username"]
{{- end -}}

{{/* The sign-in middlewares every route carries, strip first, then `extra`. */}}
{{- define "appstudio.routerMiddlewares" -}}
{{- $ns := .root.Release.Namespace -}}
{{- $name := .root.Release.Name -}}
{{- $mw := list (printf "%s-%s-strip-identity@kubernetescrd" $ns $name) (printf "%s-%s-app-auth@kubernetescrd" $ns $name) -}}
{{- range .extra -}}
{{- $mw = append $mw (printf "%s-%s-%s@kubernetescrd" $ns $name .) -}}
{{- end -}}
{{- join "," $mw -}}
{{- end -}}

{{/* appsDir as a path inside the workspace volume. */}}
{{- define "appstudio.appsSubPath" -}}
{{- $sub := trimPrefix "/workspace/" .Values.appsDir -}}
{{- if or (eq $sub .Values.appsDir) (eq $sub "") (contains ".." $sub) -}}
{{- fail (printf "appstudio: appsDir %q must be a directory inside /workspace" .Values.appsDir) -}}
{{- end -}}
{{- trimSuffix "/" $sub -}}
{{- end -}}

{{/* The app every studio has, which opencode runs from. */}}
{{- define "appstudio.firstApp" -}}
{{- printf "/workspace/%s/app" (include "appstudio.appsSubPath" .) -}}
{{- end -}}

{{/* https://<preview host>, or empty when there is no preview. */}}
{{- define "appstudio.previewUrl" -}}
{{- with include "appstudio.previewHost" . }}{{ printf "https://%s" . }}{{ end -}}
{{- end -}}

{{/*
The chrome's settings (files/index.html), as JSON inside a <script> element:
`<` is escaped so no value can close the element.
*/}}
{{- define "appstudio.chromeConfig" -}}
{{- dict "apps" (printf "/workspace/%s" (include "appstudio.appsSubPath" .)) "firstApp" (include "appstudio.firstApp" .) "platform" .Values.platformUrl "preview" (include "appstudio.previewUrl" .) | toJson | replace "<" "\\u003c" -}}
{{- end -}}

{{/* Pod template only; see "custom.podLabels" in the custom chart. */}}
{{- define "appstudio.podLabels" -}}
{{- with .Values.caelus.releaseId -}}
caelus.dev/release-id: {{ . | quote }}
{{- end -}}
{{- end -}}
