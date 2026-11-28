variable "namespace" {
  description = "Namespace to deploy into"
  type        = string
}

variable "host" {
  description = "Public hostname of the S3 endpoint, e.g. blob.freepod.eu."
  type        = string
}

variable "garage_image" {
  description = "Garage container image, pinned to an explicit version."
  type        = string
  default     = "dxflrs/garage:v2.3.0"
}

variable "kubectl_image" {
  description = "Image for the provisioning Job. Must provide curl, jq and kubectl."
  type        = string
  default     = "alpine/k8s:1.31.1"
}

variable "storage_class" {
  description = "StorageClass of the metadata and object-data volumes"
  type        = string
}

variable "meta_pvc_size" {
  description = "Size of the Garage metadata PVC (LMDB). Small, but must not be starved."
  type        = string
}

variable "data_pvc_size" {
  description = "Size of the Garage object-data PVC, the ceiling on all tenant object storage"
  type        = string
}

variable "cpu_request" {
  description = "CPU request. Idle Garage is cheap; do not over-reserve on a full node."
  type        = string
  default     = "100m"
}

variable "cpu_limit" {
  description = "CPU limit."
  type        = string
  default     = "1"
}

variable "memory_request" {
  description = "Memory request."
  type        = string
  default     = "256Mi"
}

variable "memory_limit" {
  description = "Memory limit. Caps a multipart-upload burst."
  type        = string
  default     = "1Gi"
}

# --- Provisioning ----------------------------------------------------------

variable "object_expiry_days" {
  description = "Age in days after which objects (and abandoned multipart uploads) are expired by the bucket lifecycle rules. Objects here are write-once/read-once and worthless within ~24h; 2 days leaves slack."
  type        = number
  default     = 2
}

# --- Bucket size exporter --------------------------------------------------

variable "bucket_exporter_image" {
  description = "Daemons image (daemons/) that the bucket size exporter runs from, pinned to an immutable version."
  type        = string
}

variable "bucket_exporter_read_rate" {
  description = "Bucket size reads per second. Each costs Garage about 45 ms of CPU, so this alone sets the exporter's load; see daemons/bucket-exporter/config.go for refresh times by rate."
  type        = number
  default     = 0.2
}

variable "prometheus_base_url" {
  description = "In-cluster Prometheus URL, from which the exporter recovers the last published sizes when it starts."
  type        = string
}

variable "loki_base_url" {
  description = "In-cluster Loki query API URL, for Garage's request log."
  type        = string
}

variable "service_buckets" {
  description = "Buckets for platform services, each with its own access key: name => key name, object expiry in days, and an optional size quota in bytes"
  type = map(object({
    key            = string
    expiry_days    = number
    max_size_bytes = optional(number)
  }))
  default = {}
}
