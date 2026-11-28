const socket = io();
const peerConnections = {};
const rtcConfig = { iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] };

socket.emit('join_admin_room');

socket.on('active_students_list', (streams) => {
    for (const [sid, info] of Object.entries(streams)) {
        createCameraBox(sid, info.student_name, info.test_title);
        socket.emit('request_stream', { student_sid: sid });
    }
    updateCamCount();
});

socket.on('new_student_stream', (data) => {
    createCameraBox(data.sid, data.student_name, data.test_title);
    socket.emit('request_stream', { student_sid: data.sid });
    updateCamCount();
});

socket.on('webrtc_offer', async (data) => {
    const studentSid = data.sender_sid;
    const pc = new RTCPeerConnection(rtcConfig);
    peerConnections[studentSid] = pc;

    pc.ontrack = (event) => {
        const videoEl = document.getElementById(`video-${studentSid}`);
        if (videoEl) videoEl.srcObject = event.streams[0];
    };

    pc.onicecandidate = (event) => {
        if (event.candidate) {
            socket.emit('webrtc_ice_candidate', { target_sid: studentSid, candidate: event.candidate });
        }
    };

    await pc.setRemoteDescription(new RTCSessionDescription(data.offer));
    const answer = await pc.createAnswer();
    await pc.setLocalDescription(answer);
    socket.emit('webrtc_answer', { target_sid: studentSid, answer: answer });
});

socket.on('webrtc_ice_candidate', async (data) => {
    const pc = peerConnections[data.sender_sid];
    if (pc) await pc.addIceCandidate(new RTCIceCandidate(data.candidate));
});

socket.on('student_stream_disconnected', (data) => {
    const box = document.getElementById(`cam-box-${data.sid}`);
    if (box) box.remove();
    if (peerConnections[data.sid]) {
        peerConnections[data.sid].close();
        delete peerConnections[data.sid];
    }
    updateCamCount();
    addAlertRow(new Date().toLocaleTimeString(), data.student_name, "Камера же интернет байланышы үзүлдү");
});

socket.on('new_alert_notification', (data) => {
    addAlertRow(data.timestamp, data.student_name, data.alert_type);
});

function createCameraBox(sid, name, testTitle) {
    if (document.getElementById(`cam-box-${sid}`)) return;
    const grid = document.getElementById('admin-camera-grid');
    const div = document.createElement('div');
    div.className = 'cam-box';
    div.id = `cam-box-${sid}`;
    div.innerHTML = `
        <video id="video-${sid}" autoplay playsinline></video>
        <div class="cam-label">
            <span>${name}</span>
            <span style="color:#38bdf8; font-size:12px;">${testTitle}</span>
        </div>
    `;
    grid.appendChild(div);
}

function addAlertRow(time, name, type) {
    const tbody = document.getElementById('alerts-table-body');
    if (!tbody) return;
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${time}</td><td>${name}</td><td><span class="badge-alert">${type}</span></td><td>Жаңы</td>`;
    tbody.prepend(tr);
}

function updateCamCount() {
    const countEl = document.getElementById('live-cam-count');
    if (countEl) countEl.innerText = document.querySelectorAll('.cam-box').length;
}
