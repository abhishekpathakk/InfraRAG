# Cloud and AWS Basics

## What Is Cloud Computing?
Cloud computing means renting computers, storage and other IT services over the internet and paying for what you use. You don't buy or look after your own data center. Cloud explained in layman's terms: it is like using electricity from the grid instead of owning a generator.

AWS (Amazon Web Services), Microsoft Azure and Google Cloud are three large cloud providers.

Source: https://aws.amazon.com/what-is-cloud-computing/

## IaaS vs PaaS vs SaaS: What Is the Difference?
| Model | What you get | What you still manage | Example |
| --- | --- | --- | --- |
| IaaS (Infrastructure as a Service) | Servers, storage and networking | Operating system, app and data | Amazon EC2 |
| PaaS (Platform as a Service) | A platform to run your code on | App and data | AWS Elastic Beanstalk |
| SaaS (Software as a Service) | A finished product | Your own settings and data | Gmail and other web email |

Source: https://aws.amazon.com/what-is-cloud-computing/

## What Is AWS?
AWS (Amazon Web Services) is Amazon's cloud. It rents out services such as servers (EC2), file storage (S3), databases (RDS and DynamoDB) and code that runs without servers to manage (Lambda).

## What Is an EC2 Instance?
An EC2 instance is a virtual server in AWS. You choose its CPU, memory, storage and operating system, and you can stop or delete it when you no longer need it. You look after the operating system yourself, including its updates.

Source: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/concepts.html

## What Is Amazon S3 Used For?
Amazon S3 stores files, called objects, in containers called buckets. It is used for backups, logs, images, website files and data lakes. It can hold any amount of data. S3 Standard is designed for 99.999999999% durability, so losing a file is very unlikely.

Source: https://docs.aws.amazon.com/AmazonS3/latest/userguide/DataDurability.html

## What Is a VPC?
A VPC (Virtual Private Cloud) is your own isolated network inside AWS. You split it into subnets and decide what can reach the internet. For example, a web server can sit in a public subnet and its database in a private one.

Source: https://docs.aws.amazon.com/vpc/latest/userguide/what-is-amazon-vpc.html

## Security Group vs Network ACL (NACL)
Both are firewalls in a VPC. Use security groups as the main control, and network ACLs as an extra, broader one.

| | Security group | Network ACL (NACL) |
| --- | --- | --- |
| Protects | A resource, such as an EC2 instance | A whole subnet |
| Reply traffic | Allowed automatically (stateful) | Needs its own rule (stateless) |
| Rules | Allow only | Allow and deny |

Source: https://docs.aws.amazon.com/vpc/latest/userguide/infrastructure-security.html

## What Is IAM in AWS?
AWS Identity and Access Management (IAM) controls who can sign in to AWS and what they are allowed to do. Permissions are written in policies, which you attach to users, groups or roles.

Source: https://docs.aws.amazon.com/IAM/latest/UserGuide/introduction.html

## IAM User vs IAM Role
IAM controls who can do what in an AWS account.

- **IAM user:** an identity for one person or program, with its own password or access keys that last until you change them.
- **IAM role:** an identity that a person, program or AWS service takes on for a short time. It has no password or access keys of its own and gives temporary credentials.

Prefer roles, because there is no long-lived key to leak. For example, give a Lambda function a role instead of putting access keys in its code.

Source: https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles.html

## Give an EKS Pod or Service Account Its Own IAM Role
Use EKS Pod Identity, so that pods stop using the role of the node:
1. Install the EKS Pod Identity Agent add-on once per cluster. EKS Auto Mode already includes it.
2. Create an IAM role with the permissions the app needs. Its trust policy must allow `pods.eks.amazonaws.com` to use `sts:AssumeRole` and `sts:TagSession`.
3. Link the role to the Kubernetes service account:
```bash
aws eks create-pod-identity-association \
  --cluster-name <cluster> \
  --namespace <namespace> \
  --service-account <service-account> \
  --role-arn <role-arn>
```
4. Restart the pods that use the service account, so they get the new credentials.

IAM roles for service accounts (IRSA) is the other way to do this. It uses an OIDC provider.

Source: https://docs.aws.amazon.com/eks/latest/userguide/pod-id-association.html

## What Is an AWS Region and an Availability Zone?
- **Region:** a separate geographic area, such as Mumbai (`ap-south-1`). Regions are isolated from each other, and AWS does not copy your resources between them automatically.
- **Availability Zone (AZ):** one of several isolated locations inside a Region.

Why the number of AZs matters: if everything runs in one AZ and it fails, the app is down. Run an app in at least two Availability Zones, so it stays up if one fails. Choose a Region close to your users.

Source: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/using-regions-availability-zones.html

## What Is a Lambda Function? What Is Serverless?
Serverless means that you run code without managing servers. The servers still exist, but the cloud provider looks after them.

AWS Lambda is a serverless service. A Lambda function is your code, and Lambda runs it when something happens, such as a web request or a new file in S3, and you pay for the requests and the time the code runs.

Source: https://docs.aws.amazon.com/lambda/latest/dg/welcome.html

## Lambda vs EC2: When Should I Use Each?
- **Use Lambda** for short tasks that start on an event, or for traffic that comes and goes. A standard function call can run for up to 30 minutes.
- **Use EC2** for long-running programs, steady heavy load, or when you need control of the operating system.

Source: https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html

## What Is a Lambda Cold Start?
A cold start is the extra wait when Lambda has to prepare a new environment before it runs your code. It happens on the first request after a quiet period, or when many requests arrive at once. AWS says it varies from under 100 ms to over 1 second. Loading large files, such as machine learning models, makes it longer.

To reduce it, load less at startup or use provisioned concurrency, which keeps environments ready and costs extra.

Source: https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html

## Set Lambda Provisioned Concurrency to Avoid Cold Starts
Provisioned concurrency works on a published version or an alias, not on `$LATEST`. This keeps 5 environments ready for the alias `live`:
```bash
aws lambda put-provisioned-concurrency-config \
  --function-name <function> \
  --qualifier live \
  --provisioned-concurrent-executions 5
```
You pay for these environments even when nobody calls the function. If cold starts continue, check that callers use the alias and not `$LATEST`.

Source: https://docs.aws.amazon.com/lambda/latest/dg/provisioned-concurrency.html

## Lambda Function Times Out, Also Inside a VPC
1. **Check the timeout.** The default is only 3 seconds, and the most you can set is 1,800 seconds (30 minutes):
```bash
aws lambda update-function-configuration --function-name <function> --timeout 30
```
2. **Is the function in a VPC, and does it call the internet?** A function in a VPC has no internet access by default, so the call hangs until the timeout. Put the function in private subnets and route them through a NAT gateway. A public subnet does not give it internet access.
3. **Does it call something inside the VPC, such as a database?** The security groups must allow the traffic: outbound from the function, and inbound on the database port.

Source: https://docs.aws.amazon.com/lambda/latest/dg/configuration-vpc-internet.html

## Amazon RDS vs DynamoDB
| | Amazon RDS | Amazon DynamoDB |
| --- | --- | --- |
| Type | Relational database (SQL) | NoSQL database |
| Data | Tables with fixed columns and relations | Items found by a key; items can have different fields |
| Good for | Joins, reports and complex queries | Very fast lookups by key at any scale |
| Servers | You choose an instance size | Serverless |

Source: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Introduction.html

## What Is Auto Scaling in AWS?
Auto scaling adds servers when load goes up and removes them when it goes down. In AWS, an EC2 Auto Scaling group keeps the number of instances between a minimum and a maximum that you set.

Source: https://docs.aws.amazon.com/autoscaling/ec2/userguide/what-is-amazon-ec2-auto-scaling.html

## What Is a Load Balancer?
A load balancer spreads incoming traffic across several servers, so no single one is overloaded. It checks their health and sends traffic only to the healthy ones. In AWS, this service is called Elastic Load Balancing.

Source: https://docs.aws.amazon.com/elasticloadbalancing/latest/userguide/what-is-load-balancing.html

## AWS Bill Too High: How Do I Reduce My Cloud Cost?
If your AWS bill is too high, check these in order:
1. **Find what costs the most** in AWS Cost Explorer.
2. **Remove what nobody uses,** such as stopped projects, unattached disks and old snapshots.
3. **Use smaller sizes** for servers and databases that are mostly idle.
4. **Commit to steady usage.** Savings Plans and Reserved Instances cost less in return for a 1 or 3 year commitment.
5. **Use Spot Instances** for work that can be interrupted.
6. **Set a budget alert** in AWS Budgets, so a surprise is noticed early.

Source: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/instance-purchasing-options.html

## High Availability vs Disaster Recovery
- **High availability** keeps a service running when one part fails, for example by running it in two Availability Zones.
- **Disaster recovery** brings a service back after a large failure, such as the loss of a whole Region, for example from backups.

Two targets describe disaster recovery:
- **RTO (Recovery Time Objective):** the longest acceptable time until the service is back.
- **RPO (Recovery Point Objective):** the most data you can accept losing, measured in time. An RPO of one hour needs a backup at least every hour.

Source: https://docs.aws.amazon.com/wellarchitected/latest/reliability-pillar/disaster-recovery-dr-objectives.html

## What Is an ETL Pipeline?
ETL means extract, transform, load. It is how data teams bring data together:
1. **Extract:** read data from sources such as databases, files or APIs.
2. **Transform:** clean it and put it into one format.
3. **Load:** write it to a data warehouse.

In ELT the last two steps swap: the raw data is loaded first and transformed there.

Source: https://aws.amazon.com/what-is/etl/

## What Is Apache Airflow?
Apache Airflow is an open-source tool to build, schedule and monitor workflows, such as data pipelines. You describe a workflow in Python as a DAG, a set of tasks with an order. A web page shows which runs worked or failed.

Source: https://airflow.apache.org/docs/apache-airflow/stable/index.html

## Data Lake vs Data Warehouse
| | Data lake | Data warehouse |
| --- | --- | --- |
| Data | Raw, in any format | Cleaned and structured |
| When it is processed | Later, when someone needs it | Before it is stored |
| Mostly used for | Exploration and machine learning | Reports and business intelligence |
| AWS example | Amazon S3 | Amazon Redshift |

Source: https://aws.amazon.com/compare/the-difference-between-a-data-warehouse-data-lake-and-data-mart/
