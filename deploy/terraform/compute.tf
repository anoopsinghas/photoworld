# Latest Oracle Linux 9 image compatible with the chosen shape.
# `oci_core_images` filters by shape architecture automatically, so this
# works for both x86 (E2.1.Micro) and ARM (A1.Flex).
data "oci_core_images" "os" {
  compartment_id           = var.compartment_ocid
  operating_system         = "Oracle Linux"
  operating_system_version = "9"
  shape                    = var.instance_shape
  sort_by                  = "TIMECREATED"
  sort_order               = "DESC"
}

locals {
  cloud_init = file("${path.module}/cloud-init.yaml.tftpl")
}

resource "oci_core_instance" "vm" {
  compartment_id      = var.compartment_ocid
  availability_domain = data.oci_identity_availability_domains.ads.availability_domains[var.availability_domain_index].name
  display_name        = var.project
  shape               = var.instance_shape

  create_vnic_details {
    subnet_id        = oci_core_subnet.subnet.id
    nsg_ids          = [oci_core_network_security_group.nsg.id]
    assign_public_ip = true
    hostname_label   = "photoworld"
  }

  source_details {
    source_type             = "image"
    source_id               = data.oci_core_images.os.images[0].id
    boot_volume_size_in_gbs = 50
  }

  metadata = {
    ssh_authorized_keys = var.ssh_public_key
    user_data           = base64encode(local.cloud_init)
  }

  freeform_tags = { Project = var.project }

  # Never let a subsequent apply recreate the instance — cloud-init only runs on
  # first boot, and metadata drift would force-replace and wipe the local SQLite DB.
  lifecycle {
    ignore_changes = [metadata, source_details]
  }
}
