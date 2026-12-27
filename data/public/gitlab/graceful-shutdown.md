# macOS runner managers: graceful shutdown procedure

This applies to the macOS runner managers (`runners-manager-saas-macos-*`
VMs in `gitlab-ci-155816`). On the
[Kubernetes runner managers](../linux/kubernetes-runner-managers.md) the
pod's termination grace period is the graceful shutdown and no manual
procedure exists.

## Preflight checklist

Before you will start any work

1. [ ] Make sure that you have [access to the macOS runner infrastructure](access.md) and a working `knife`
   setup for [chef-repo](https://gitlab.com/gitlab-com/gl-infra/chef-repo).
1. [ ] [Not in a PCL time window](../README.md#production-change-lock-pcl).
1. [ ] [Change Management](https://handbook.gitlab.com/handbook/engineering/infrastructure-platforms/change-management/) issue was
   created for the change that requires the usage of Graceful Shutdown.

## What is Graceful Shutdown

However jobs are physically executed in different environments depending on the configured executors, the full data
about the job, it's current status, buffer of the log, details about connection to the execution environment etc.
are stored in GitLab Runner process' memory.

Simple termination of a Runner that is currently handling a running job have very negative consequences:

1. From GitLab's (so also user's!) perspective the job looks like cancelled. As such cancel is not asked nor expected
   by the user, it's perceived as a system failure and in a bigger scale will be reported as a platform outage.

1. Despite the job log is anymore updated nor the status is passed, the job execution keeps happening because nothing
   have requested it termination. This may also have negative consequences, depending on what the job was doing.

As each of our Runner Managers is handling even up to ~800 jobs at once, terminating the process with - for example -
`kill -9 PID_OF_RUNNER` means that these 800 jobs will be left unhandled and look like unwillingly canceled from the
GitLab user perspective.

For that purpose GitLab Runner have built in procedure that we name `Graceful Shutdown`.

When Graceful Shutdown is initiated, Runner process stops asking for new jobs but continues to execute the ones that
were already started. Only when the last job is finished and the job status is updated on GitLab side, the process
exits.

Now, because jobs can hang, we need to be able to force the shutdown.

In case of our CI Runners fleet, the Runners are installed as `systemd` services. The service definition is overridden
to use the `SIGQUIT` signal to initiate Graceful Shutdown. The service is also configured to force-terminate the process
after 7200 seconds, which should be enough for most of the legitimate jobs to exit.

To handle Runner termination, configuration changes and new version deployments we have dedicated scripting
that orchestrates all required commands.

### Graceful Shutdown and the blue/green deployments

Each macOS shard has a `blue` and a `green` deployment. As running Graceful Shutdown means that a Runner
doesn't request new jobs, only one deployment of a shard may be shut down at a time: never stop both
`runners-manager-saas-macos-medium-m1-blue-*` and `runners-manager-saas-macos-medium-m1-green-*` at once. See
[blue-green-deployment.md](blue-green-deployment.md).

## Graceful Shutdown scripting

We have a script at `/root/runner_upgrade.sh` that abstracts all the steps needed for Graceful Shutdown handling.
The script is added from the
[`cookbook-wrapper-gitlab-runner` cookbook](https://gitlab.com/gitlab-cookbooks/cookbook-wrapper-gitlab-runner/-/blob/master/files/default/runner_upgrade.sh).

Always use it instead of interacting directly with Systemd's Runner service or with the process itself (for example
don't use the `kill` command!).

## Graceful Shutdown procedures

All commands that are described bellow can be executed either directly on the host (after SSH-ing there) or through
`knife ssh`. by specifying a node selector or a role selector.

With node selector remember to match only one node of a specific type at once.

With role selector, always use the shard and colour role, for example `runners-manager-saas-macos-medium-m1-blue`
rather than `runners-manager`. Also always use the `-C 1` flag to instruct `knife ssh` to run the command on only
one runner at a time.

### How to stop Runner Manager with Graceful Shutdown

1. Run the stop script:

    ```shell
    sudo /root/runner_upgrade.sh stop
    ```

    This command will suspend `chef-client` (to make sure it will not restart Runner's service automatically nor add
    any other unexpected change) and terminate Runner's process with the usage of Graceful Shutdown.

1. Do whatever you needed to do with terminated Runner.

1. Restart the Runner with:

    ```shell
    sudo /root/runner_upgrade.sh update
    ```

    This will restore the `chef-client`, cleanup old non-removed Docker Machine VMs that were left, refresh the
    configuration and finally start the Runner process.

### How to stop or restart Runner Manager's VM with Graceful Shutdown

1. Do shutdown

    1. If you want to stop the VM

        1. Run the script:

            ```shell
            sudo /root/runner_upgrade.sh stop_and_poweroff
            ```

            This command will suspend `chef-client` (to make sure it will not restart Runner's service automatically nor add
            any other unexpected change) and terminate Runner's process with the usage of Graceful Shutdown. Finally it
            will turn off the VM.

        1. Do whatever you needed to do with Runner's VM terminated.

        1. Restart the VM in GCP console.

    1. If you want to restart the VM, run the script:

        ```shell
        sudo /root/runner_upgrade.sh stop_and_reboot
        ```

        This command will suspend `chef-client` (to make sure it will not restart Runner's service automatically nor add
        any other unexpected change) and terminate Runner's process with the usage of Graceful Shutdown. Finally it
        will reboot the VM.

1. Restart the Runner with:

    ```shell
    sudo /root/runner_upgrade.sh update
    ```

    This will restore the `chef-client`, cleanup old non-removed Docker Machine VMs that were left, refresh the
    configuration and finally start the Runner process.

### How to proceed Runner Manager configuration changes with Graceful Shutdown

If your [configuration change](configuration.md) requires a shutdown of the Runner, it's easiest to follow
the [deployment procedure](deployment.md).
