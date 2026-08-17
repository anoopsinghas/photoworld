data "oci_identity_availability_domains" "ads" {
  compartment_id = var.tenancy_ocid
}

resource "oci_core_vcn" "vcn" {
  compartment_id = var.compartment_ocid
  cidr_blocks    = ["10.1.0.0/16"] # 10.0.0.0/16 is used by the mnts VCN — pick a different range to be safe
  display_name   = "${var.project}-vcn"
  dns_label      = "photoworld"
  freeform_tags  = { Project = var.project }
}

resource "oci_core_internet_gateway" "igw" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.vcn.id
  display_name   = "${var.project}-igw"
  enabled        = true
  freeform_tags  = { Project = var.project }
}

resource "oci_core_route_table" "rt" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.vcn.id
  display_name   = "${var.project}-rt"

  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.igw.id
  }

  freeform_tags = { Project = var.project }
}

# NSG attached to the VNIC — mirrors the mnts stack. Prior versions used a
# subnet-level security list; NSG-on-VNIC is what mnts uses in production and
# tests cleanly.
resource "oci_core_network_security_group" "nsg" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.vcn.id
  display_name   = "${var.project}-nsg"
  freeform_tags  = { Project = var.project }
}

resource "oci_core_network_security_group_security_rule" "ssh" {
  network_security_group_id = oci_core_network_security_group.nsg.id
  description               = "SSH from admin IP"
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = var.ssh_ingress_cidr
  source_type               = "CIDR_BLOCK"

  tcp_options {
    destination_port_range {
      min = 22
      max = 22
    }
  }
}

resource "oci_core_network_security_group_security_rule" "http" {
  network_security_group_id = oci_core_network_security_group.nsg.id
  description               = "HTTP"
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = "0.0.0.0/0"
  source_type               = "CIDR_BLOCK"

  tcp_options {
    destination_port_range {
      min = 80
      max = 80
    }
  }
}

resource "oci_core_network_security_group_security_rule" "https" {
  network_security_group_id = oci_core_network_security_group.nsg.id
  description               = "HTTPS"
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = "0.0.0.0/0"
  source_type               = "CIDR_BLOCK"

  tcp_options {
    destination_port_range {
      min = 443
      max = 443
    }
  }
}

resource "oci_core_network_security_group_security_rule" "egress_all" {
  network_security_group_id = oci_core_network_security_group.nsg.id
  description               = "Allow all outbound"
  direction                 = "EGRESS"
  protocol                  = "all"
  destination               = "0.0.0.0/0"
  destination_type          = "CIDR_BLOCK"
}

resource "oci_core_subnet" "subnet" {
  compartment_id             = var.compartment_ocid
  vcn_id                     = oci_core_vcn.vcn.id
  cidr_block                 = "10.1.1.0/24"
  display_name               = "${var.project}-subnet"
  dns_label                  = "public"
  route_table_id             = oci_core_route_table.rt.id
  # Bind explicitly to the VCN's default SL so removing our custom SL doesn't
  # leave the subnet with a stale association. Traffic is gated by the NSG on
  # the VNIC — the VCN default SL is essentially a pass-through.
  security_list_ids          = [oci_core_vcn.vcn.default_security_list_id]
  prohibit_public_ip_on_vnic = false
  freeform_tags              = { Project = var.project }
}
