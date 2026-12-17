{{- define "roados.labels" -}}
app.kubernetes.io/part-of: roados
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end }}
{{- define "roados.secretName" -}}
{{- if .Values.secrets.existingSecret }}{{ .Values.secrets.existingSecret }}{{ else }}{{ .Release.Name }}-secrets{{ end -}}
{{- end }}
{{- define "roados.backendImage" -}}
{{ .Values.image.backend.repository }}:{{ .Values.image.backend.tag }}
{{- end }}
{{- define "roados.env" -}}
- { name: ROADOS_ENV, value: {{ .Values.env | quote }} }
- { name: EVENT_BUS, value: {{ .Values.eventBus | quote }} }
{{- if .Values.kafka.fromSecret }}
- name: KAFKA_BOOTSTRAP_SERVERS
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: KAFKA_BOOTSTRAP_SERVERS } }
- name: KAFKA_SASL_USERNAME
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: KAFKA_SASL_USERNAME } }
- name: KAFKA_SASL_PASSWORD
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: KAFKA_SASL_PASSWORD } }
{{- else }}
- { name: KAFKA_BOOTSTRAP_SERVERS, value: {{ .Values.kafka.bootstrap | quote }} }
{{- end }}
- { name: KAFKA_SECURITY_PROTOCOL, value: {{ .Values.kafka.securityProtocol | quote }} }
- { name: KAFKA_REPLICATION_FACTOR, value: {{ .Values.kafka.replicationFactor | quote }} }
- { name: TRUSTED_PROXY_HOPS, value: {{ .Values.trustedProxyHops | quote }} }
- { name: PUBLIC_WEB_URL, value: {{ .Values.publicWebUrl | quote }} }
- { name: S3_ENDPOINT_URL, value: {{ .Values.s3.endpointUrl | quote }} }
- { name: S3_BUCKET, value: {{ .Values.s3.bucket | quote }} }
- { name: S3_REGION, value: {{ .Values.s3.region | quote }} }
- { name: SMTP_HOST, value: {{ .Values.smtp.host | quote }} }
- { name: SMTP_PORT, value: {{ .Values.smtp.port | quote }} }
- { name: OSRM_URL, value: {{ .Values.osrmUrl | quote }} }
- { name: OTEL_EXPORTER_OTLP_ENDPOINT, value: {{ .Values.otlpEndpoint | quote }} }
- { name: CORS_ORIGINS, value: {{ printf "[\"%s\"]" .Values.publicWebUrl | quote }} }
- name: DATABASE_URL
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: DATABASE_URL } }
- name: REDIS_URL
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: REDIS_URL } }
- name: JWT_SECRET
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: JWT_SECRET } }
{{- if .Values.s3.endpointUrl }}
- name: S3_ACCESS_KEY
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: S3_ACCESS_KEY } }
- name: S3_SECRET_KEY
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: S3_SECRET_KEY } }
{{- else }}
- { name: S3_ACCESS_KEY, value: "" }
- { name: S3_SECRET_KEY, value: "" }
{{- end }}
{{- end }}
{{- define "roados.podSecurity" -}}
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  seccompProfile: { type: RuntimeDefault }
{{- end }}
{{- define "roados.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: { drop: ["ALL"] }
{{- end }}
