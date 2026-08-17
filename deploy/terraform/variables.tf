variable "tenancy_ocid" {
  description = "OCID of your OCI tenancy (Profile → Tenancy in the console)"
  type        = string
}

variable "user_ocid" {
  description = "OCID of the OCI user Terraform authenticates as"
  type        = string
}

variable "fingerprint" {
  description = "Fingerprint of the API signing key uploaded to the OCI user"
  type        = string
}

variable "private_key_path" {
  description = "Path to the PEM private key matching the fingerprint above"
  type        = string
}

variable "region" {
  description = "OCI region for the VM and bucket (e.g. us-phoenix-1, us-sanjose-1)"
  type        = string
}

variable "compartment_ocid" {
  description = "Compartment OCID for the VM, VCN, bucket, dynamic group, and policy. Use the tenancy OCID for the root compartment."
  type        = string
}

variable "availability_domain_index" {
  description = "0-indexed AD to place the VM in. Bump to 1 or 2 if AD-1 has no capacity."
  type        = number
  default     = 0
}

variable "ssh_public_key" {
  description = "Your SSH public key (contents, not path). e.g. file(\"~/.ssh/id_ed25519.pub\")"
  type        = string
}

variable "ssh_ingress_cidr" {
  description = "CIDR allowed to SSH in on port 22. Tighten to your home IP/32."
  type        = string
  default     = "0.0.0.0/0"
}

variable "instance_shape" {
  description = "Compute shape. E2.1.Micro is Always Free x86; VM.Standard.A1.Flex is Always Free Ampere ARM."
  type        = string
  default     = "VM.Standard.E2.1.Micro"
}

variable "bucket_name" {
  description = "Object Storage bucket name for photo blobs"
  type        = string
  default     = "photoworld"
}

variable "project" {
  description = "Freeform-tag Project value applied to resources"
  type        = string
  default     = "photoworld"
}
