(() => {
    "use strict";
    const el = id => document.getElementById(id);
    const utc = time => time ? time.replace("T", " ").replace("+00:00", " UTC") : "—";
    const khz = hz => (hz / 1000).toFixed(3).replace(/0+$/, "").replace(/\.$/, "") + " kHz";
    const text = (id, value) => { el(id).textContent = value; };
    function render(data) {
        text("fax-count", data.archive.count);
        text("fax-today", data.archive.today);
        text("fax-active", data.active_decoders.length);
        text("fax-storage", (data.archive.bytes / 1048576).toFixed(1) + " / " + data.limits.max_mib + " MiB");
        text("fax-latest", "Latest: " + utc(data.archive.latest));
        text("fax-state", !data.background_enabled ? "Background Fax disabled" :
            data.scheduler_enabled ? "Scheduler enabled" : "Scheduler disabled");
        let message = data.archive_enabled ? "" : "Persistent archive is disabled. ";
        if (!data.background_enabled) message += "Enable background decoding and the Fax service in Settings.";
        else if (!data.scheduler_enabled) message += "Scheduled decoding is disabled.";
        else if (data.active_decoders.length === 0) message += "No background fax decoders running. A compatible, active SDR profile is required.";
        else message += "Background fax decoders running.";
        text("fax-status-message", message);
        const decoders = el("fax-decoders");
        decoders.replaceChildren();
        for (const decoder of data.active_decoders) {
            const row = document.createElement("li");
            row.textContent = [khz(decoder.frequency_hz), decoder.sdr, decoder.profile, decoder.source].filter(Boolean).join(" · ");
            decoders.append(row);
        }
        const windows = el("fax-windows");
        windows.replaceChildren();
        for (const item of data.windows.slice(0, 8)) {
            const row = document.createElement("div");
            row.className = "fax-window";
            const label = document.createElement("strong");
            label.textContent = item.active ? "In window" : "Upcoming";
            if (item.active) label.className = "fax-live";
            const summary = document.createElement("span");
            summary.textContent = (item.station || "Custom") + " · " + utc(item.broadcast_at) + " · " + item.frequencies_hz.map(khz).join(", ");
            const end = document.createElement("span");
            end.textContent = "Decoder: " + utc(item.decoder_start) + " – " + utc(item.decoder_end);
            row.append(label, summary, end);
            windows.append(row);
        }
    }
    async function refresh() {
        try {
            const response = await fetch("api/weatherfax/v1/status", {cache: "no-store"});
            if (!response.ok) throw new Error("status unavailable");
            render(await response.json());
        } catch (err) {
            text("fax-status-message", "Live status unavailable. Retrying…");
        } finally {
            window.setTimeout(refresh, 15000);
        }
    }
    refresh();
})();
