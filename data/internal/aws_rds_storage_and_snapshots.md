# AWS RDS Runbook: Increase Storage, Snapshots & Restore

## Overview & Symptoms
Use this runbook when an Amazon RDS DB instance is running out of disk space, or when you need to back up or restore an RDS database.
- **Symptoms:** the instance status is `storage-full`, the CloudWatch metric `FreeStorageSpace` is close to zero, or the database stops accepting connections or writes.
- **Early warning:** create a CloudWatch alarm on `FreeStorageSpace`, so you can act before the instance is full.
- **Scope:** RDS DB instances. Aurora manages its storage differently and is not covered here.

## Immediate Triage Commands
Check the status, the allocated storage and the autoscaling limit:
```bash
aws rds describe-db-instances \
  --db-instance-identifier <db-instance> \
  --query 'DBInstances[0].[DBInstanceStatus,AllocatedStorage,MaxAllocatedStorage,StorageType]'
```

## Increase RDS Storage
Read this before you change the size:
- The new size must be at least 10% larger than the current one.
- **Allocated storage can never be reduced**, and you pay for the larger size every month.
- Scaling storage usually causes no outage.

In the console: **RDS > Databases > your instance > Modify > Allocated storage**. Enter the new size, choose **Continue**, then **Apply immediately**, then **Modify DB instance**.

With the AWS CLI, sizes are in GiB:
```bash
aws rds modify-db-instance \
  --db-instance-identifier <db-instance> \
  --allocated-storage <new-size-gib> \
  --apply-immediately
```
Without `--apply-immediately`, the change waits for the next maintenance window. The same command recovers an instance whose status is `storage-full`.

### Verify the RDS storage change
The status becomes `storage-optimization`, which can take several hours. You can change the storage again only after it completes, and at most four times in 24 hours.
```bash
aws rds describe-db-instances \
  --db-instance-identifier <db-instance> \
  --query 'DBInstances[0].[DBInstanceStatus,AllocatedStorage]'
```

## Turn On RDS Storage Autoscaling
Autoscaling grows the storage by itself when free space stays at or below 10% for at least five minutes. Turning it on needs no reboot and causes no downtime. Set an upper limit in GiB that fits your budget. AWS recommends at least 26% above the current size:
```bash
aws rds modify-db-instance \
  --db-instance-identifier <db-instance> \
  --max-allocated-storage <limit-gib>
```
- To turn autoscaling off, set `--max-allocated-storage` to the current allocated storage.
- Autoscaling never shrinks storage, and it cannot always keep up with a large data load.

## Back Up RDS with a Snapshot
Take a manual snapshot before an upgrade or any risky change. The instance must be in the `available` state. On a Single-AZ instance, a snapshot briefly suspends I/O, from a few seconds to a few minutes.
```bash
aws rds create-db-snapshot \
  --db-instance-identifier <db-instance> \
  --db-snapshot-identifier <snapshot-name>
```
Manual snapshots do not expire, so delete the ones you no longer need.

## Restore an RDS Snapshot
A restore always creates a **new** DB instance. You cannot restore a snapshot into an existing one.
```bash
aws rds restore-db-instance-from-db-snapshot \
  --db-instance-identifier <new-db-instance> \
  --db-snapshot-identifier <snapshot-name>
```
After the restore:
1. Wait until the new instance is `available`. It keeps loading data in the background, so the first reads can be slow.
2. Check its parameter group and security group. It gets the defaults unless you chose others.
3. Point the application at the new endpoint.

The new instance cannot have less storage than the snapshot.

## Restore RDS to a Point in Time
Use this to go back to just before a bad change, such as a deleted table. It works within the backup retention period and also creates a new instance:
```bash
aws rds restore-db-instance-to-point-in-time \
  --source-db-instance-identifier <db-instance> \
  --target-db-instance-identifier <new-db-instance> \
  --restore-time <YYYY-MM-DDTHH:MM:SSZ>
```
The `LatestRestorableTime` field in `describe-db-instances` shows the most recent time you can choose.

## References
Checked against the Amazon RDS User Guide on 24 December 2026:
- [Scaling up DB instance storage](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIOPS.ModifyingExisting.ScalingUp.html)
- [Storage autoscaling](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIOPS.Autoscaling.html)
- [Restoring from a DB snapshot](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_RestoreFromSnapshot.html)
- [Point-in-time restore](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html)
