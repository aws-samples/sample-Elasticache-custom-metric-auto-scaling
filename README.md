# Custom metric auto scaling for Amazon ElastiCache for Valkey and Redis OSS

This repository contains the sample code for the AWS Database Blog post [Auto scale Amazon ElastiCache for Valkey and Redis OSS on custom metrics](https://aws.amazon.com/blogs/database/auto-scale-amazon-elasticache-for-valkey-and-redis-oss-on-custom-metrics/). The sample scales the shards of a cluster mode enabled Amazon ElastiCache for Valkey or Amazon ElastiCache for Redis OSS cluster on `NetworkBaselineUsageOutPercentage`. This metric reports the outbound network utilization of each node as a percentage of its baseline bandwidth. The predefined metrics for ElastiCache auto scaling track only CPU and memory, so a cluster can reach its bandwidth limit before a CPU or memory policy reacts.

## How it works

Amazon CloudWatch publishes `NetworkBaselineUsageOutPercentage` for each node, but a target tracking policy needs one value for the cluster. An Amazon EventBridge rule runs an AWS Lambda function every minute. The function finds the busiest node in each shard, averages those values across the shards, and publishes the result as the custom metric `BusiestNodeNetworkBaselineUsageOutPercentage` in the `Custom/ElastiCache` namespace. A target tracking policy in AWS Application Auto Scaling tracks the custom metric and adds or removes shards.

## Repository contents

The blog post uses each of the following files. The last column shows the step of the post that uses the file.

| File | Description | Step in the post |
|---|---|---|
| `elasticache-autoscaling-demo.yaml` | AWS CloudFormation template that creates the demo environment, including the Lambda function that publishes the custom metric | Step 1 |
| `policy-NetworkBaselineUsageOutPercentage.json` | Target tracking configuration for the custom metric | Step 3 |
| `ecload.py` | Python load script that writes large values to the cluster and then reads them to raise the outbound bandwidth of each primary node. It runs on the load generator instance. | Step 4 |

The template creates the following resources:

- A virtual private cloud (VPC) has two public subnets and two private subnets across two Availability Zones.
- A cluster mode enabled replication group in the private subnets runs Valkey 9.1 or Redis OSS 7.1. It starts with two shards and one replica per shard, with encryption in transit and at rest and Multi-AZ.
- An Amazon Elastic Compute Cloud (Amazon EC2) load generator in a private subnet has no inbound rules, and you connect to it through AWS Systems Manager Session Manager. A NAT gateway in a public subnet provides outbound internet access.
- The Lambda function and the EventBridge rule publish the custom metric. An AWS Key Management Service (AWS KMS) key encrypts the log group of the function.

## Prerequisites

- You need an AWS account with an AWS Identity and Access Management (IAM) principal that can deploy the CloudFormation stack, use Application Auto Scaling, and start a Session Manager session.
- You need access to AWS CloudShell in the Region where you deploy the sample. CloudShell includes the AWS Command Line Interface (AWS CLI) and Git.
- The Region must offer ElastiCache for Valkey 9.1 and the node type that you choose. At the time of writing, Valkey 9.1 isn't available in the Middle East (UAE) Region.
- Your ElastiCache node quota in the Region must allow eight nodes, because the cluster grows to four shards with one replica each.
- The VPC Block Public Access settings in the Region must allow outbound traffic from the demo VPC.

## Deploy the sample

Run the following commands in CloudShell. They match Step 1 of the blog post.

1. Copy this repository from GitHub to CloudShell. The `git clone` command creates a folder named `sample-Elasticache-custom-metric-auto-scaling` in your home directory and copies the files from the repository into it. The `cd` command makes it the current folder, so the commands that follow can find the template.

```bash
git clone https://github.com/aws-samples/sample-Elasticache-custom-metric-auto-scaling.git
cd sample-Elasticache-custom-metric-auto-scaling
```

2. Check the template for syntax errors.

```bash
aws cloudformation validate-template \
  --template-body file://elasticache-autoscaling-demo.yaml
```

3. Deploy the template. To use ElastiCache for Redis OSS or a different node type, change the `Engine` or `CacheNodeType` parameter. If you change the `ReplicationGroupId` parameter, also replace `ec-autoscale-demo` with the new ID in the `Value` field of `policy-NetworkBaselineUsageOutPercentage.json` and in the commands in this README and the blog post. The Lambda function publishes the custom metric with the replication group ID as its dimension, so the policy tracks a metric that never receives data if the two IDs don't match. The command returns when the stack is complete, after several minutes.

```bash
aws cloudformation deploy \
  --template-file elasticache-autoscaling-demo.yaml \
  --stack-name ec-autoscale-demo \
  --parameter-overrides \
    Engine=valkey \
    ReplicationGroupId=ec-autoscale-demo \
    CacheNodeType=cache.m7g.large \
  --capabilities CAPABILITY_IAM
```

4. Wait until the cluster is available, and check its shard count. The first command returns when the cluster is available, and the second prints a table with a status of `available` and two shards.

```bash
aws elasticache wait replication-group-available \
  --replication-group-id ec-autoscale-demo

aws elasticache describe-replication-groups \
  --replication-group-id ec-autoscale-demo \
  --query "ReplicationGroups[0].{Status:Status,Shards:length(NodeGroups)}" \
  --output table
```

5. Follow Steps 2 through 5 of the blog post. You register the scalable target, apply the target tracking policy in `policy-NetworkBaselineUsageOutPercentage.json`, download `ecload.py` to the load generator instance to generate load, and watch the cluster scale out and back in.

The policy uses a target value of 20 percent, which is intentionally low so that the demo scales out quickly on large node types. Use 10 for xlarge node types, because their baseline bandwidth is twice that of the large ones.

## Clean up

To avoid ongoing charges, run the following commands in CloudShell. The first command deregisters the scalable target, which also deletes the scaling policy and its alarms. The second block waits until no scaling activity is in progress, deletes the stack, and waits until the deletion finishes.

```bash
aws application-autoscaling deregister-scalable-target \
  --service-namespace elasticache \
  --scalable-dimension elasticache:replication-group:NodeGroups \
  --resource-id replication-group/ec-autoscale-demo
```

```bash
aws elasticache wait replication-group-available \
  --replication-group-id ec-autoscale-demo &&
aws cloudformation delete-stack --stack-name ec-autoscale-demo &&
aws cloudformation wait stack-delete-complete --stack-name ec-autoscale-demo
```

## Cost

The sample creates billable resources, including the cluster nodes, the load generator instance, the NAT gateway, the Lambda function, the custom metric, the AWS KMS key, and data transfer between Availability Zones. The load script reads large values continuously from primaries in both Availability Zones, so the data transfer charge can exceed the node charges. If you clean up within about 2 hours, the walkthrough costs approximately $10 in US East (N. Virginia).

## Security

The template is designed for a short demo in a test account. It leaves out production controls such as VPC endpoints in place of the NAT gateway, VPC flow logs, explicit Amazon Elastic Block Store (Amazon EBS) encryption on the load generator, and client authentication on the cluster. The template includes checkov skip entries that give the reason for each accepted finding.

See [CONTRIBUTING](CONTRIBUTING.md#security-issue-notifications) for more information.

## License

This library is licensed under the MIT-0 License. See the LICENSE file.
