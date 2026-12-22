# Fleet page

All receivers on one page, on the phone and the computer: is it running, how many people are listening,
and one button that updates them all.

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
- **Restart** restarts OpenWebRX+ on that receiver, not the whole machine.
- **Log** shows the last update that was started from the page.

If a new version does not start, the receiver goes back to the one before by itself, as always.

## Who can do what

- Tailscale tells the page who is asking. Only logins you allowed get an answer.
- The page logs in to receivers as the user `k2aam-fleet`, with a key that can only ask for the status
  and the log, start the update, and restart OpenWebRX+. It cannot open a shell or change settings.
- During an update the receiver's own user may use `sudo` without a password. That permission is removed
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
| **Update failed** | Press **Log**. The reason is at the end |

`./fleet.sh uninstall` removes everything from the machine you run it on.
