{{- define "orszem.name" -}}
{{- .Release.Name | trunc 40 | trimSuffix "-" -}}
{{- end -}}

{{- define "orszem.labels" -}}
app.kubernetes.io/name: orszem
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Values.image.tag | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "orszem.selector" -}}
app.kubernetes.io/name: orszem
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "orszem.image" -}}
{{ .Values.image.repository }}:{{ .Values.image.tag }}
{{- end -}}

{{/* Ha nincs megadva allowlist és fut a demo, pontosan a két demo-szolgáltatás engedélyezett. */}}
{{- define "orszem.allowlist" -}}
{{- if .Values.config.targetAllowlist -}}
{{ .Values.config.targetAllowlist }}
{{- else if .Values.demo.enabled -}}
^({{ include "orszem.name" . }}-demo-target|{{ include "orszem.name" . }}-webhook-sink)$
{{- end -}}
{{- end -}}

{{/* Közös környezeti változók. A jelszó Secretből jön, minden más ConfigMapből. */}}
{{- define "orszem.env" -}}
envFrom:
  - configMapRef:
      name: {{ include "orszem.name" . }}-config
env:
  - name: DATABASE_PASSWORD
    valueFrom:
      secretKeyRef:
        name: {{ .Values.existingSecret }}
        key: DATABASE_PASSWORD
{{- end -}}

{{- define "orszem.podSecurityContext" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "orszem.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: [ALL]
{{- end -}}

{{/*
Az alkalmazás-podok addig nem indulnak el, amíg a DB sémája nem az image-hez tartozó
migrációs verzión áll. Így a sorrend a telepítés módjától (Helm, Argo CD) függetlenül
helyes, és frissítéskor az új podok megvárják a migrációt.
*/}}
{{- define "orszem.waitForSchema" -}}
- name: wait-for-schema
  image: {{ include "orszem.image" . }}
  imagePullPolicy: {{ .Values.image.pullPolicy }}
  command: ["python", "-m", "orszem.cli", "wait-for-schema", "--timeout", "600"]
  {{- include "orszem.env" . | nindent 2 }}
  securityContext:
    {{- include "orszem.containerSecurityContext" . | nindent 4 }}
  resources:
    requests: { cpu: 10m, memory: 64Mi }
    limits: { cpu: 200m, memory: 128Mi }
{{- end -}}
