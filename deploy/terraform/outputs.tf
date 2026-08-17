output "public_ip" {
  description = "Public IPv4 of the PhotoWorld VM"
  value       = oci_core_instance.vm.public_ip
}

output "instance_ocid" {
  description = "VM OCID (matches the dynamic group rule)"
  value       = oci_core_instance.vm.id
}

output "bucket_name" {
  description = "Object Storage bucket used by PhotoWorld"
  value       = oci_objectstorage_bucket.photoworld.name
}

output "ssh_command" {
  description = "Command to SSH into the VM"
  value       = "ssh opc@${oci_core_instance.vm.public_ip}"
}

output "rsync_command" {
  description = "Command to push app code from Mac to the VM"
  value       = "rsync -avz --exclude .venv --exclude .idea --exclude __pycache__ --exclude _fake_bucket --exclude 'photoworld.db*' --exclude .remember /Users/singh.anoop/PycharmProjects/PhotoWorld/ opc@${oci_core_instance.vm.public_ip}:/opt/photoworld/"
}
