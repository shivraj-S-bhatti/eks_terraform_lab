variable "project_name" {
  description = "Short project slug used in names and tags."
  type        = string
  default     = "eks-terraform-lab"
}

variable "environment" {
  description = "Environment name."
  type        = string
  default     = "dev"
}

variable "aws_region" {
  description = "AWS region for the EKS cluster."
  type        = string
  default     = "us-east-1"
}

variable "cluster_version" {
  description = "Kubernetes version for EKS."
  type        = string
  default     = "1.31"
}

variable "vpc_cidr" {
  description = "CIDR block for the lab VPC."
  type        = string
  default     = "10.42.0.0/16"
}

variable "node_instance_type" {
  description = "Managed node group instance type."
  type        = string
  default     = "m6i.large"
}

variable "node_group_min_size" {
  description = "Minimum number of worker nodes."
  type        = number
  default     = 2
}

variable "node_group_desired_size" {
  description = "Desired number of worker nodes."
  type        = number
  default     = 3
}

variable "node_group_max_size" {
  description = "Maximum number of worker nodes."
  type        = number
  default     = 6
}

variable "extra_tags" {
  description = "Additional tags applied to supported AWS resources."
  type        = map(string)
  default     = {}
}
