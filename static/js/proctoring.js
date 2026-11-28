const socket = io();
let localStream = null;
let peerConnections = {};
let currentQuestion = 0;
let savedAnswers = JSON.parse(localStorage.getItem(`testpro_ans_${TEST_ID}`)) || {};
let testActive = false;
let faceModel = null;
let lastAlertTime = 0;

const rtcConfig = { iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] };

document.getElementById('start-cam-btn').addEventListener('click', async () => {
    try {
        const constraints = {
            video: { facingMode: { ideal: 'user' }, width: { ideal: 640 }, height: { ideal: 480 } },
            audio: false
        };
        localStream = await navigator.mediaDevices.getUserMedia(constraints);
        const videoEl = document.getElementById('localVideo');
        videoEl.srcObject = localStream;

        document.getElementById('camera-permission-modal').style.display = 'none';
        document.getElementById('test-workspace').style.display = 'block';
        testActive = true;

        localStream.getVideoTracks()[0].onended = () => {
            sendAlert("Камера өчүрүлдү же уруксат токтотулду");
        };

        socket.emit('student_stream_ready', { test_id: TEST_ID, test_title: TEST_TITLE });

        startTimer();
        restoreSavedAnswers();
        initFaceDetection(videoEl);
    } catch (err) {
        alert("Камерага уруксат берилген жок! Телефон браузеринде камерага уруксат бериңиз.");
    }
});

socket.on('admin_requests_stream', async (data) => {
    if (!localStream) return;
    const adminSid = data.admin_sid;
    const pc = new RTCPeerConnection(rtcConfig);
    peerConnections[adminSid] = pc;

    localStream.getTracks().forEach(track => pc.addTrack(track, localStream));

    pc.onicecandidate = (event) => {
        if (event.candidate) {
            socket.emit('webrtc_ice_candidate', { target_sid: adminSid, candidate: event.candidate });
        }
    };

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    socket.emit('webrtc_offer', { target_sid: adminSid, offer: offer });
});

socket.on('webrtc_answer', async (data) => {
    const pc = peerConnections[data.sender_sid];
    if (pc) await pc.setRemoteDescription(new RTCSessionDescription(data.answer));
});

socket.on('webrtc_ice_candidate', async (data) => {
    const pc = peerConnections[data.sender_sid];
    if (pc) await pc.addIceCandidate(new RTCIceCandidate(data.candidate));
});

async function initFaceDetection(videoEl) {
    if (typeof blazeface === 'undefined') return;
    faceModel = await blazeface.load();
    setInterval(async () => {
        if (!testActive || !faceModel) return;
        const predictions = await faceModel.estimateFaces(videoEl, false);
        const statusEl = document.getElementById('proctor-status');

        if (predictions.length === 0) {
            statusEl.style.color = '#ef4444';
            statusEl.innerText = "⚠ Камерада адам көрүнбөй жатат!";
            sendAlert("Камерада адам көрүнбөй калды");
        } else if (predictions.length > 1) {
            statusEl.style.color = '#ef4444';
            statusEl.innerText = "⚠ Камерадан бир нече адам көрүндү!";
            sendAlert("Камерадан бир нече адам көрүндү");
        } else {
            statusEl.style.color = '#15803d';
            statusEl.innerText = "● Камера активдүү, 1 адам аныкталды.";
        }
    }, 4000);
}

document.addEventListener('visibilitychange', () => {
    if (testActive && document.hidden) {
        sendAlert("Окуучу тест баракчасынан башка өтмөккө (Tab) өттү");
    }
});

window.addEventListener('blur', () => {
    if (testActive) {
        sendAlert("Браузер терезеси фокусту жоготту");
    }
});

window.addEventListener('offline', () => {
    if (testActive) {
        alert("Интернет байланышы үзүлдү!");
    }
});

function sendAlert(message) {
    const now = Date.now();
    if (now - lastAlertTime < 5000) return;
    lastAlertTime = now;
    socket.emit('proctoring_alert', { test_id: TEST_ID, alert_type: message });
}

function showQuestion(index) {
    document.querySelectorAll('.question-slide').forEach(el => el.style.display = 'none');
    document.getElementById(`q-slide-${index}`).style.display = 'block';
    currentQuestion = index;
}
function nextQuestion() { if (currentQuestion < TOTAL_QUESTIONS - 1) showQuestion(currentQuestion + 1); }
function prevQuestion() { if (currentQuestion > 0) showQuestion(currentQuestion - 1); }

function saveAnswer(qId, option, qIndex) {
    savedAnswers[qId] = option;
    localStorage.setItem(`testpro_ans_${TEST_ID}`, JSON.stringify(savedAnswers));
    document.getElementById(`nav-btn-${qIndex}`).style.background = '#38bdf8';
    document.getElementById(`nav-btn-${qIndex}`).style.color = '#fff';
}

function restoreSavedAnswers() {
    for (const [qId, opt] of Object.entries(savedAnswers)) {
        const radio = document.querySelector(`input[name="q_${qId}"][value="${opt}"]`);
        if (radio) radio.checked = true;
    }
}

function startTimer() {
    const totalSec = (typeof TOTAL_SECONDS !== 'undefined' && TOTAL_SECONDS > 0) ? TOTAL_SECONDS : timeRemaining;
    const interval = setInterval(() => {
        if (!testActive) { clearInterval(interval); return; }
        timeRemaining--;
        let m = Math.floor(timeRemaining / 60);
        let s = timeRemaining % 60;
        document.getElementById('timer').innerText = `${m}:${s < 10 ? '0' : ''}${s}`;

        const bar = document.getElementById('timer-bar');
        if (bar && totalSec > 0) {
            const pct = Math.max(0, (timeRemaining / totalSec) * 100);
            bar.style.width = pct + '%';
            if (pct <= 15) {
                bar.style.background = '#ef4444';
            }
        }

        if (timeRemaining <= 0) {
            clearInterval(interval);
            finishTest(true);
        }
    }, 1000);
}

function finishTest(auto = false) {
    if (!auto && !confirm("Тестти аяктоону каалайсызбы?")) return;
    testActive = false;

    fetch(`/student/test/${TEST_ID}/submit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ answers: savedAnswers })
    })
    .then(res => res.json())
    .then(data => {
        localStorage.removeItem(`testpro_ans_${TEST_ID}`);
        if (localStream) localStream.getTracks().forEach(t => t.stop());
        document.getElementById('test-workspace').style.display = 'none';
        document.getElementById('result-modal').style.display = 'block';
        document.getElementById('result-summary').innerHTML =
            `Туура жооптор: <strong>${data.correct} / ${data.total}</strong><br>Жыйынтык: <strong>${data.percent}%</strong>`;
    });
}