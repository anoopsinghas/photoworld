resource "oci_identity_dynamic_group" "photoworld_vms" {
  compartment_id = var.tenancy_ocid
  name           = "${var.project}-vms"
  description    = "PhotoWorld VMs — instance-principal access to the photoworld bucket"
  matching_rule  = "ALL {instance.id = '${oci_core_instance.vm.id}'}"
  freeform_tags  = { Project = var.project }
}

resource "oci_identity_policy" "photoworld_bucket_access" {
  compartment_id = var.compartment_ocid
  name           = "${var.project}-bucket-access"
  description    = "Let PhotoWorld VMs manage objects and PARs in the photoworld bucket"

  statements = [
    "Allow dynamic-group ${oci_identity_dynamic_group.photoworld_vms.name} to manage object-family in compartment id ${var.compartment_ocid} where target.bucket.name='${var.bucket_name}'",
    "Allow dynamic-group ${oci_identity_dynamic_group.photoworld_vms.name} to read buckets in compartment id ${var.compartment_ocid} where target.bucket.name='${var.bucket_name}'",
    "Allow dynamic-group ${oci_identity_dynamic_group.photoworld_vms.name} to use buckets in compartment id ${var.compartment_ocid} where all { target.bucket.name='${var.bucket_name}', any { request.permission='PAR_MANAGE' } }",
  ]

  freeform_tags = { Project = var.project }
}
