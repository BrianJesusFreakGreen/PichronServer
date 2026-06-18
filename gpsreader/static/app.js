const state = {
    map: null,
    trackLayer: null,
    sessionLayer: null,
    tempLineLayer: null,
    sessions: [],
    tracks: [],
    selectedSessionIds: new Set(),
    lapLayers: new Map(),
    lineTool: null,
    linePoints: [],
    pendingLine: null,
    pendingLineLayer: null,
    pendingMarkers: [],
};

const lapColors = [
    "#e03131",
    "#f08c00",
    "#1971c2",
    "#2f9e44",
    "#9c36b5",
    "#0ca678",
    "#343a40",
    "#c2255c",
    "#5f3dc4",
];

function element(id) {
    return document.getElementById(id);
}

async function api(path, options = {}) {
    const response = await fetch(path, {
        headers: {
            "Content-Type": "application/json",
            ...(options.headers || {}),
        },
        ...options,
    });

    if (!response.ok) {
        const text = await response.text();
        throw new Error(text || response.statusText);
    }

    return response.json();
}

function formatDate(value) {
    if (!value) {
        return "Undated";
    }
    return new Date(value).toLocaleDateString();
}

function formatTime(value) {
    if (!value) {
        return "";
    }
    return new Date(value).toLocaleTimeString([], {
        hour: "numeric",
        minute: "2-digit",
    });
}

function formatDuration(seconds) {
    if (seconds === null || seconds === undefined) {
        return "N/A";
    }
    const minutes = Math.floor(seconds / 60);
    const remainder = seconds - minutes * 60;
    if (minutes > 0) {
        return `${minutes}:${remainder.toFixed(2).padStart(5, "0")}`;
    }
    return `${remainder.toFixed(2)}s`;
}

function secondsBetweenIso(startValue, endValue) {
    if (!startValue || !endValue) {
        return null;
    }

    const seconds = (new Date(endValue).getTime() - new Date(startValue).getTime()) / 1000;
    if (!Number.isFinite(seconds) || seconds < 0) {
        return null;
    }
    return seconds;
}

function setStatus(id, text, kind = "") {
    const node = element(id);
    node.textContent = text;
    node.classList.remove("good", "bad");
    if (kind) {
        node.classList.add(kind);
    }
}

function initMap() {
    state.map = L.map("map", {
        zoomControl: true,
    }).setView([39.51132, -77.12506], 20);

    const satelliteLayer = L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        {
            maxNativeZoom: 19,
            maxZoom: 22,
            attribution: "Tiles &copy; Esri; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
        },
    ).addTo(state.map);

    const streetLayer = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxNativeZoom: 19,
        maxZoom: 22,
        attribution: "&copy; OpenStreetMap contributors",
    });

    L.control.layers(
        {
            Satellite: satelliteLayer,
            "Street Map": streetLayer,
        },
        null,
        {
            position: "bottomleft",
        },
    ).addTo(state.map);

    state.trackLayer = L.layerGroup().addTo(state.map);
    state.sessionLayer = L.layerGroup().addTo(state.map);
    state.tempLineLayer = L.layerGroup().addTo(state.map);
    state.map.on("click", handleLineClick);
}

async function refreshAll() {
    await Promise.all([loadSessions(), loadTracks()]);
    renderSessions();
    renderSelects();
    await refreshMap();
}

async function loadSessions() {
    state.sessions = await api("/api/sessions");
    if (state.selectedSessionIds.size === 0 && state.sessions.length > 0) {
        state.selectedSessionIds.add(Number(state.sessions[0].id));
    }

    const knownIds = new Set(state.sessions.map((session) => Number(session.id)));
    state.selectedSessionIds = new Set(
        [...state.selectedSessionIds].filter((sessionId) => knownIds.has(sessionId)),
    );
}

async function loadTracks() {
    state.tracks = await api("/api/tracks");
}

function renderSessions() {
    const list = element("sessionList");
    list.replaceChildren();

    if (state.sessions.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.textContent = "No sessions";
        list.appendChild(empty);
        return;
    }

    let currentDate = null;
    state.sessions.forEach((session) => {
        const dateLabel = formatDate(session.started_at);
        if (dateLabel !== currentDate) {
            currentDate = dateLabel;
            const dateNode = document.createElement("div");
            dateNode.className = "date-group";
            dateNode.textContent = dateLabel;
            list.appendChild(dateNode);
        }

        const row = document.createElement("label");
        row.className = "session-item";

        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = state.selectedSessionIds.has(Number(session.id));
        checkbox.addEventListener("change", async () => {
            const id = Number(session.id);
            if (checkbox.checked) {
                state.selectedSessionIds.add(id);
            } else {
                state.selectedSessionIds.delete(id);
            }
            await refreshMap();
        });

        const name = document.createElement("div");
        name.className = "session-name";
        name.textContent = session.name || `Session ${session.id}`;

        const meta = document.createElement("div");
        meta.className = "session-meta";
        const track = session.track_name || "Unassigned";
        meta.textContent = `${formatTime(session.started_at)} - ${track} - ${session.point_count} pts`;

        row.append(checkbox, name, meta);
        list.appendChild(row);
    });
}

function renderSelects() {
    const trackSelect = element("trackSelect");
    const assignTrackSelect = element("assignTrackSelect");
    const assignSessionSelect = element("assignSessionSelect");

    const previousTrack = trackSelect.value;
    const previousAssignTrack = assignTrackSelect.value;
    const previousAssignSession = assignSessionSelect.value;

    trackSelect.replaceChildren();
    assignTrackSelect.replaceChildren();
    assignSessionSelect.replaceChildren();

    const noTrackOption = document.createElement("option");
    noTrackOption.value = "";
    noTrackOption.textContent = "Unassigned";
    assignTrackSelect.appendChild(noTrackOption);

    state.tracks.forEach((track) => {
        const option = document.createElement("option");
        option.value = track.id;
        option.textContent = track.name;
        trackSelect.appendChild(option.cloneNode(true));
        assignTrackSelect.appendChild(option);
    });

    state.sessions.forEach((session) => {
        const option = document.createElement("option");
        option.value = session.id;
        option.textContent = session.name || `Session ${session.id}`;
        assignSessionSelect.appendChild(option);
    });

    if (previousTrack) {
        trackSelect.value = previousTrack;
    }
    if (previousAssignTrack) {
        assignTrackSelect.value = previousAssignTrack;
    }
    if (previousAssignSession) {
        assignSessionSelect.value = previousAssignSession;
    }
}

async function refreshMap() {
    const selectedIds = [...state.selectedSessionIds];
    const sessionQuery = selectedIds.length > 0 ? selectedIds.join(",") : "-1";
    const payload = await api(`/api/map-data?session_ids=${sessionQuery}`);

    state.trackLayer.clearLayers();
    state.sessionLayer.clearLayers();
    state.lapLayers.clear();

    const bounds = L.latLngBounds();
    drawTracks(payload.tracks, bounds);
    drawSessions(payload.sessions, bounds);
    renderLaps(payload.sessions);

    if (bounds.isValid()) {
        state.map.fitBounds(bounds.pad(0.12), {
            maxZoom: 21,
        });
    }
}

function drawTracks(tracks, bounds) {
    tracks.forEach((track) => {
        if (!track.timing_line) {
            return;
        }

        const line = track.timing_line;
        const coordinates = [
            [line.lat1, line.lon1],
            [line.lat2, line.lon2],
        ];
        const trackLine = L.polyline(coordinates, {
            color: "#111827",
            opacity: 1,
            weight: 4,
        }).bindTooltip(`${track.name}: start/finish`);

        trackLine.on("click", (event) => {
            if (
                state.lineTool
                && state.lineTool.type === "select-edit"
                && Number(track.id) === Number(state.lineTool.trackId)
            ) {
                if (event.originalEvent) {
                    L.DomEvent.stopPropagation(event.originalEvent);
                }
                stageExistingLine(track);
            }
        });

        trackLine.addTo(state.trackLayer);

        coordinates.forEach((coordinate) => bounds.extend(coordinate));
    });
}

function drawSessions(sessions, bounds) {
    sessions.forEach((session) => {
        const pointsByLap = new Map();
        const lapLookup = new Map();
        session.laps.forEach((lap) => {
            lapLookup.set(Number(lap.lap_number), lap);
        });

        session.points.forEach((point) => {
            const lap = Number(point.lap_number || 0);
            if (!pointsByLap.has(lap)) {
                pointsByLap.set(lap, []);
            }
            pointsByLap.get(lap).push(point);
        });

        const sortedLapNumbers = [...pointsByLap.keys()].sort((first, second) => first - second);
        sortedLapNumbers.forEach((lapNumber, index) => {
            const points = pointsByLap.get(lapNumber);
            const nextLapPoints = pointsByLap.get(sortedLapNumbers[index + 1]) || [];
            const layerKey = `${session.id}:${lapNumber}`;
            const lapLayer = L.layerGroup().addTo(state.sessionLayer);
            state.lapLayers.set(layerKey, lapLayer);
            const color = lapColors[lapNumber % lapColors.length];
            const linePoints = nextLapPoints.length > 0
                ? [...points, nextLapPoints[0]]
                : points;
            const coordinates = linePoints.map((point) => [point.lat, point.lon]);
            coordinates.forEach((coordinate) => bounds.extend(coordinate));

            if (coordinates.length >= 2) {
                L.polyline(coordinates, {
                    color,
                    opacity: 0.95,
                    weight: 4,
                })
                    .bindTooltip(`${session.name || `Session ${session.id}`} / Lap ${lapNumber}`)
                    .addTo(lapLayer);
            }

            points.forEach((point) => {
                L.circleMarker([point.lat, point.lon], {
                    color,
                    fill: true,
                    fillColor: color,
                    fillOpacity: 0.65,
                    opacity: 1,
                    radius: 2.5,
                    weight: 1.5,
                })
                    .bindTooltip(pointTooltip(session, point, lapNumber, lapLookup), {
                        direction: "top",
                        opacity: 0.95,
                        sticky: true,
                    })
                    .addTo(lapLayer);
            });
        });
    });
}

function pointTooltip(session, point, lapNumber, lapLookup) {
    const lap = lapLookup.get(Number(lapNumber));
    const lapStartTime = lap?.started_at || session.started_at;
    const elapsed = secondsBetweenIso(lapStartTime, point.sample_time_utc);
    return [
        `<b>${session.name || `Session ${session.id}`}</b>`,
        `Lap: ${lapNumber}`,
        `Elapsed: ${formatDuration(elapsed)}`,
        `Speed: ${Number(point.speed_mph).toFixed(2)} mph`,
        `RPM: ${Number(point.rpm).toFixed(0)}`,
    ].join("<br>");
}

function renderLaps(sessions) {
    const list = element("lapList");
    list.replaceChildren();

    const rendered = [];
    sessions.forEach((session) => {
        if (session.laps.length === 0 && session.points.length > 0) {
            rendered.push({
                key: `${session.id}:0`,
                color: lapColors[0],
                name: `${session.name || `Session ${session.id}`} / Lap 0`,
                meta: `${session.points.length} pts`,
            });
        }

        session.laps.forEach((lap) => {
            rendered.push({
                key: `${session.id}:${lap.lap_number}`,
                color: lap.color,
                name: `${session.name || `Session ${session.id}`} / ${lap.label}`,
                meta: `${formatDuration(lap.duration_seconds)} - ${lap.status}`,
            });
        });
    });

    if (rendered.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.textContent = "No laps";
        list.appendChild(empty);
        return;
    }

    rendered.forEach((lap) => {
        const row = document.createElement("label");
        row.className = "lap-item";

        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = true;
        checkbox.addEventListener("change", () => {
            const layer = state.lapLayers.get(lap.key);
            if (!layer) {
                return;
            }
            if (checkbox.checked) {
                layer.addTo(state.sessionLayer);
            } else {
                layer.remove();
            }
        });

        const name = document.createElement("div");
        name.className = "lap-name";
        const swatch = document.createElement("span");
        swatch.className = "lap-swatch";
        swatch.style.background = lap.color;
        name.append(swatch, document.createTextNode(lap.name));

        const meta = document.createElement("div");
        meta.className = "lap-meta";
        meta.textContent = lap.meta;

        row.append(checkbox, name, meta);
        list.appendChild(row);
    });
}

function selectedTrack() {
    const trackId = Number(element("trackSelect").value);
    return state.tracks.find((track) => Number(track.id) === trackId) || null;
}

function setLineActionsVisible(visible, allowRecalc = false) {
    element("lineActionButtons").hidden = !visible;
    element("saveLineRecalcButton").hidden = !allowRecalc;
}

function resetLineTool(message = "Ready") {
    state.lineTool = null;
    state.linePoints = [];
    state.pendingLine = null;
    state.pendingLineLayer = null;
    state.pendingMarkers = [];
    state.tempLineLayer.clearLayers();
    setLineActionsVisible(false);
    element("lineToolStatus").textContent = message;
}

function armNewTrackTool(name) {
    resetLineTool();
    state.lineTool = {
        type: "new",
        name,
    };
    element("lineToolStatus").textContent = "Pick point 1";
}

function armMoveLineTool(trackId) {
    resetLineTool();
    state.lineTool = {
        type: "select-edit",
        trackId,
    };
    element("lineToolStatus").textContent = "Click the selected start/finish line";
}

function handleLineClick(event) {
    if (!state.lineTool || state.lineTool.type !== "new") {
        return;
    }

    const point = [event.latlng.lat, event.latlng.lng];
    state.linePoints.push(point);
    L.circleMarker(point, {
        color: "#111827",
        fill: true,
        fillColor: "#ffffff",
        fillOpacity: 1,
        radius: 5,
        weight: 2,
    }).addTo(state.tempLineLayer);

    if (state.linePoints.length === 1) {
        element("lineToolStatus").textContent = "Pick point 2";
        return;
    }

    stagePendingLine(state.linePoints[0], state.linePoints[1], {
        type: "new",
        name: state.lineTool.name,
    });
}

function stageExistingLine(track) {
    if (!track.timing_line) {
        element("lineToolStatus").textContent = "Track has no line";
        return;
    }

    const line = track.timing_line;
    stagePendingLine(
        [line.lat1, line.lon1],
        [line.lat2, line.lon2],
        {
            type: "edit",
            trackId: Number(track.id),
            name: track.name,
        },
    );
}

function stagePendingLine(first, second, tool) {
    state.lineTool = tool;
    state.linePoints = [first, second];
    state.pendingLine = {
        lat1: first[0],
        lon1: first[1],
        lat2: second[0],
        lon2: second[1],
    };
    state.tempLineLayer.clearLayers();

    state.pendingLineLayer = L.polyline([first, second], {
        color: "#00a3a3",
        dashArray: "8 6",
        opacity: 1,
        weight: 5,
    }).addTo(state.tempLineLayer);

    state.pendingMarkers = [first, second].map((point, index) => {
        const marker = L.marker(point, {
            draggable: true,
            title: index === 0 ? "Start line endpoint 1" : "Start line endpoint 2",
        }).addTo(state.tempLineLayer);

        marker.on("drag", () => {
            const latLng = marker.getLatLng();
            state.linePoints[index] = [latLng.lat, latLng.lng];
            updatePendingLineFromMarkers();
        });

        return marker;
    });

    setLineActionsVisible(true, tool.type === "edit");
    element("lineToolStatus").textContent = tool.type === "edit"
        ? "Drag endpoints, then save"
        : "Review new line, then save";
}

function updatePendingLineFromMarkers() {
    if (state.pendingMarkers.length !== 2 || !state.pendingLineLayer) {
        return;
    }

    const first = state.pendingMarkers[0].getLatLng();
    const second = state.pendingMarkers[1].getLatLng();
    const firstPoint = [first.lat, first.lng];
    const secondPoint = [second.lat, second.lng];
    state.linePoints = [firstPoint, secondPoint];
    state.pendingLine = {
        lat1: first.lat,
        lon1: first.lng,
        lat2: second.lat,
        lon2: second.lng,
    };
    state.pendingLineLayer.setLatLngs([firstPoint, secondPoint]);
}

async function savePendingLine(recalculateExistingSessions = false) {
    if (!state.lineTool || !state.pendingLine) {
        return;
    }

    const payload = {
        ...state.pendingLine,
        recalculate_existing_sessions: recalculateExistingSessions,
    };

    try {
        if (state.lineTool.type === "new") {
            await api("/api/tracks", {
                method: "POST",
                body: JSON.stringify({
                    ...payload,
                    name: state.lineTool.name,
                }),
            });
        } else if (state.lineTool.type === "edit") {
            await api(`/api/tracks/${state.lineTool.trackId}/timing-line`, {
                method: "PUT",
                body: JSON.stringify(payload),
            });
        }

        const message = recalculateExistingSessions ? "Saved and recalculated" : "Saved";
        resetLineTool(message);
        await refreshAll();
    } catch (error) {
        element("lineToolStatus").textContent = "Save failed";
        console.error(error);
    }
}

async function assignTrack() {
    const sessionId = element("assignSessionSelect").value;
    const trackValue = element("assignTrackSelect").value;
    if (!sessionId) {
        return;
    }

    await api(`/api/sessions/${sessionId}/assign-track`, {
        method: "POST",
        body: JSON.stringify({
            track_id: trackValue ? Number(trackValue) : null,
        }),
    });
    await refreshAll();
}

async function importLog(seedDefaultTrack) {
    const path = element("importPathInput").value.trim();
    if (!path) {
        return;
    }

    const selectedTrack = element("trackSelect").value;
    const result = await api("/api/import-log", {
        method: "POST",
        body: JSON.stringify({
            path,
            track_id: selectedTrack ? Number(selectedTrack) : null,
            seed_default_track: seedDefaultTrack,
        }),
    });

    state.selectedSessionIds.add(Number(result.session_id));
    await refreshAll();
}

async function updateSerialStatus() {
    try {
        const status = await api("/api/serial/status");
        const text = status.running
            ? `Running ${status.port} (${status.points_received} pts)`
            : status.last_error || "Idle";
        element("serialStatus").textContent = text;
    } catch (error) {
        element("serialStatus").textContent = "Unavailable";
    }
}

function bindControls() {
    element("refreshButton").addEventListener("click", refreshAll);
    element("newTrackButton").addEventListener("click", () => {
        const name = element("trackNameInput").value.trim();
        if (!name) {
            element("lineToolStatus").textContent = "Name required";
            return;
        }
        armNewTrackTool(name);
    });

    element("editLineButton").addEventListener("click", () => {
        const track = selectedTrack();
        if (!track) {
            element("lineToolStatus").textContent = "Select track";
            return;
        }
        armMoveLineTool(Number(track.id));
    });

    element("saveLineOnlyButton").addEventListener("click", () => {
        savePendingLine(false);
    });

    element("saveLineRecalcButton").addEventListener("click", () => {
        savePendingLine(true);
    });

    element("cancelLineButton").addEventListener("click", () => {
        resetLineTool("Canceled");
    });

    element("assignTrackButton").addEventListener("click", () => {
        assignTrack().catch((error) => {
            console.error(error);
        });
    });

    element("importLogButton").addEventListener("click", () => {
        importLog(false).catch((error) => {
            console.error(error);
            element("serialStatus").textContent = "Import failed";
        });
    });

    element("seedImportButton").addEventListener("click", () => {
        importLog(true).catch((error) => {
            console.error(error);
            element("serialStatus").textContent = "Import failed";
        });
    });

    element("serialStartButton").addEventListener("click", async () => {
        const port = element("serialPortInput").value.trim();
        if (!port) {
            return;
        }
        await api("/api/serial/start", {
            method: "POST",
            body: JSON.stringify({
                port,
                baud_rate: 115200,
            }),
        });
        await updateSerialStatus();
    });

    element("serialStopButton").addEventListener("click", async () => {
        await api("/api/serial/stop", {
            method: "POST",
            body: JSON.stringify({}),
        });
        await updateSerialStatus();
        await refreshAll();
    });
}

async function boot() {
    initMap();
    bindControls();
    try {
        const health = await api("/api/health");
        setStatus("serviceStatus", health.ok ? "Ready" : "Error", health.ok ? "good" : "bad");
        await refreshAll();
    } catch (error) {
        console.error(error);
        setStatus("serviceStatus", "Error", "bad");
    }
    await updateSerialStatus();
    window.setInterval(updateSerialStatus, 4000);
}

boot();
