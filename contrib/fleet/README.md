# Fleet page

All receivers on one page, on the phone and the computer: is it running, how many people are listening,
and one button that updates them all. It can also install Linux updates and reboot a machine.

<img src="../images/fleet-phone.jpg" width="300" alt="The Fleet page on a phone, with example data">

One machine, the **control machine**, runs the page and reaches the others over SSH. The page is only
on your Tailscale network, never on the internet.

## Set it up

You need Tailscale on every receiver, and on the phone and computer you will use.

1. **On the control machine**, as your normal user:

   ```bash
   cd ~/openwebrx-k2aam/contrib/fleet
   ./fleet.sh install optiplexsdr
   ```

   The first time, Tailscale may print a link for turning on HTTPS. Open it, and the script goes on.
   At the end it prints the address of the page.
2. **Add the other receivers**, still on the control machine. The address at the end is optional; the
   **Listen** button opens it.

   ```bash
   ./fleet.sh add websdrv2 user@100.x.y.z https://sdr.example.com
   ```

   It asks for that receiver's password this one time. Passwords are not stored.
3. **Open the page** with Tailscale on. On an iPhone, tap Share, then **Add to Home Screen**. On a Mac,
   in Safari, choose File, then **Add to Dock**.
4. **Let somebody else in** with the login they use for Tailscale: `./fleet.sh allow ryan@example.com`

`./fleet.sh list` shows what is set up. `remove NAME` and `deny LOGIN` take things off again.

## What the buttons do

- **Update** runs the same one-line update as always. It asks once more before it starts, and
  listeners drop briefly. Several receivers go **one at a time**, in the order of the list. If one fails, the rest are
  left alone. If one is offline, it is skipped. You can close the page meanwhile.
- **Update Linux** installs the system's own updates (Debian or Ubuntu), one machine at a time, and checks
  that the receiver still answers. It leaves OpenWebRX+ and its libraries alone, because those must match
  the fork; the normal update takes care of them. It does not move to a new Debian release or remove old
  packages. Each receiver looks for new Linux updates once a day.

Under **More**:

- **Log** shows the last update that was started from the page.
- **Terminal** opens an SSH session with your own login, in the Terminal app on a Mac. A phone needs an
  SSH app that opens `ssh://` links.
- **Restart receiver** restarts OpenWebRX+ there, not the whole machine.
- **Reboot machine** is needed now and then to finish Linux updates; the page says when. Nobody can press
  a power button from here, so for a remote machine pick a moment when somebody could.

If a new version of the receiver does not start, the receiver goes back to the one before by itself, as always.

## From the terminal

The same things, on the control machine:

```bash
./fleet.sh status            # all receivers at a glance
./fleet.sh update            # update them all, or: ./fleet.sh update websdrv2
./fleet.sh linux             # Linux updates on all, or on the ones you name
./fleet.sh restart websdrv2  # restart OpenWebRX+ there
./fleet.sh reboot websdrv2   # reboot that machine
```

It asks before it does anything, then shows the progress. Ctrl+C only stops watching.

## Who can do what

- Tailscale tells the page who is asking. Only logins you allowed get an answer.
- The page logs in to receivers as the user `k2aam-fleet`, with a key that can only ask for the status
  and the log, start the two kinds of update, restart OpenWebRX+, and reboot. It cannot open a shell or change settings.
- During a receiver update its own user may use `sudo` without a password. That permission is removed
  at the end, and expires after 90 minutes if the machine loses power.
- An update installs whatever is on the `master` branch of this repository. Whoever can push there
  controls the receivers, so use two-factor sign-in on GitHub.
- A program on the control machine itself could pretend to be you to the page. All it could do is what
  the buttons do.

## When something is wrong

| You see | Try |
| --- | --- |
| The page does not open | Is Tailscale on, on the phone too? On the control machine: `systemctl status k2aam-fleet` |
| "may not use this page" | `./fleet.sh allow LOGIN`, with the login shown in the message |
| **Offline**, but the receiver is up | From the control machine: `ssh user@that-receiver`. If that works, `add` it again |
| "cannot log in to it as k2aam-fleet" when adding | If that receiver uses Tailscale SSH, or `AllowUsers` in its SSH settings, allow the user `k2aam-fleet` there |
| **Linux update failed**, "package system needs repair" | In a terminal on that machine: `sudo dpkg --configure -a` |
| **Update failed** | Press **Log**. The reason is at the end |

`./fleet.sh uninstall` removes everything from the machine you run it on.
