variable "cluster_name" {
  description = "A kind cluster neve"
  type        = string
  default     = "orszem"
}

variable "node_image" {
  description = "A kind node image-e (a Kubernetes verziót ez rögzíti)"
  type        = string
  default     = "kindest/node:v1.35.0"
}

variable "app_namespaces" {
  description = "Az alkalmazás környezetei; mindegyik külön névtér, külön titkokkal"
  type        = set(string)
  default     = ["orszem-dev", "orszem-prod"]
}

variable "argocd_chart_version" {
  type    = string
  default = "10.20.9"
}

variable "monitoring_chart_version" {
  type    = string
  default = "96.2.0"
}
