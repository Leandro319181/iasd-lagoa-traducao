var transcriptEl  = document.getElementById('transcript');
var statusEl      = document.getElementById('status');
var audioToggleEl = document.getElementById('audio-toggle');

var eventSource  = null;
var audioEnabled = true;
var wakeLock     = null;

// --- Fila de Áudio (estado: 'idle' | 'playing') ---
var audioState = 'idle';
var audioQueue = [];
var audioEl    = new Audio();

audioEl.addEventListener('ended', function () {
    audioState = 'idle';
    playNext();
});

audioEl.addEventListener('error', function () {
    console.warn('[Audio] Erro no elemento, avançando fila');
    audioState = 'idle';
    playNext();
});

var MAX_AUDIO_QUEUE = 3;

function playAudio(audioId) {
    // Se acumulou demasiados áudios à espera, descarta os mais antigos para não atrasar
    while (audioQueue.length >= MAX_AUDIO_QUEUE) {
        audioQueue.shift();
    }
    audioQueue.push(audioId);
    if (audioState === 'idle') {
        playNext();
    }
}

function playNext() {
    if (audioQueue.length === 0) { audioState = 'idle'; return; }
    if (!audioEnabled) { audioQueue = []; audioState = 'idle'; return; }

    audioState = 'playing';
    var id = audioQueue.shift();
    audioEl.src = '/audio/' + id;
    audioEl.play().catch(function (err) {
        console.warn('[Audio] play() bloqueado:', err.message);
        // Guarda na fila — toca no próximo toque do utilizador
        audioQueue.unshift(id);
        audioState = 'idle';
    });
}

// Tenta retomar fila bloqueada no primeiro toque
document.addEventListener('touchstart', function () {
    if (audioState === 'idle' && audioQueue.length > 0) {
        playNext();
    }
}, { passive: true });

// --- Wake Lock (mantém ecrã aceso) ---
function requestWakeLock() {
    if (!('wakeLock' in navigator)) return;
    navigator.wakeLock.request('screen').then(function (lock) {
        wakeLock = lock;
        console.log('[WakeLock] Ecrã bloqueado.');
        lock.addEventListener('release', function () {
            console.log('[WakeLock] Libertado — a renovar...');
            requestWakeLock();
        });
    }).catch(function (err) {
        console.warn('[WakeLock] Não disponível:', err.message);
    });
}

function startKeepAwake() {
    if ('wakeLock' in navigator) {
        requestWakeLock();
    } else {
        var v = document.getElementById('keepawake');
        if (v) {
            var p = v.play();
            if (p && p.catch) {
                p.catch(function (err) {
                    console.warn('[KeepAwake] play() bloqueado:', err && err.message ? err.message : err);
                });
            }
        }
    }
}

// --- Ecrã inicial (toque para desbloquear áudio + manter ecrã ligado) ---
var SILENT_WAV = 'data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA';

function startSession() {
    startKeepAwake();
    if (audioState === 'idle') {
        audioEl.src = SILENT_WAV;
        var p = audioEl.play();
        if (p && p.then) {
            p.then(function () {
                audioEl.pause();
                if (audioQueue.length > 0 && audioEnabled) {
                    playNext();
                }
            }).catch(function () {});
        }
    }
    var overlay = document.getElementById('start-overlay');
    if (overlay) {
        overlay.style.display = 'none';
    }
}

document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') {
        startKeepAwake();
        if (!eventSource || eventSource.readyState === EventSource.CLOSED) {
            connect();
        }
    }
});

// Registar Service Worker (PWA)
if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(function (err) {
        console.warn('[SW] Registo falhou:', err);
    });
}

// --- Áudio ON/OFF ---
function toggleAudio() {
    audioEnabled = !audioEnabled;
    if (audioEnabled) {
        audioToggleEl.textContent = '🔊 Audio ON';
        audioToggleEl.className   = 'audio-btn audio-on';
    } else {
        audioToggleEl.textContent = '🔇 Audio OFF';
        audioToggleEl.className   = 'audio-btn audio-off';
        audioQueue = [];
        audioEl.pause();
        audioState = 'idle';
    }
}

// --- Conexão SSE ---
function connect() {
    if (eventSource) { eventSource.close(); }
    eventSource = new EventSource('/events');

    eventSource.onopen = function () {
        statusEl.textContent = '🔴 LIVE';
        statusEl.className   = 'status live';
    };

    eventSource.onmessage = function (event) {
        var data;
        try { data = JSON.parse(event.data); }
        catch (e) { return; }

        if (data.status === 'connected') return;

        if (data.action === 'reload') {
            location.reload(true);
            return;
        }

        if (data.action === 'shutdown') {
            transcriptEl.textContent = 'The service has ended. Thank you! 🙏';
            transcriptEl.classList.remove('waiting');
            audioQueue = [];
            audioEl.pause();
            audioState = 'idle';
            if (eventSource) { eventSource.close(); }
            return;
        }

        // Comando do operador: mutar todos
        if (data.action === 'mute') {
            audioEnabled = false;
            audioToggleEl.textContent = '🔇 Audio OFF';
            audioToggleEl.className   = 'audio-btn audio-off';
            audioQueue = [];
            audioEl.pause();
            audioState = 'idle';
            return;
        }

        if (data.action === 'worship') {
            if (data.on) {
                transcriptEl.textContent = '🎵 Worship in progress — translation resumes after the song';
                transcriptEl.classList.remove('waiting');
                audioQueue = [];
                audioEl.pause();
                audioState = 'idle';
            } else {
                transcriptEl.textContent = data.paused
                    ? 'Waiting for the service to begin...'
                    : 'Translation resumed…';
                transcriptEl.classList.remove('waiting');
            }
            return;
        }

        if (data.text) {
            transcriptEl.textContent = data.text;
            transcriptEl.classList.remove('waiting');
        }

        if (data.audio_id && audioEnabled) {
            playAudio(data.audio_id);
        }
    };

    eventSource.onerror = function () {
        statusEl.textContent = '⚫ OFFLINE';
        statusEl.className   = 'status offline';
        eventSource.close();
        setTimeout(connect, 3000);
    };
}

connect();


function sendFeedback() {
    var text = document.getElementById('feedback-text').value.trim();
    var statusEl = document.getElementById('feedback-status');
    var btn = document.getElementById('feedback-btn');
    if (!text) {
        statusEl.textContent = 'Please write a message first.';
        statusEl.style.color = '#dc3545';
        return;
    }
    btn.disabled = true;
    btn.textContent = 'Sending...';
    fetch('/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: text })
    })
    .then(function(res) { return res.json(); })
    .then(function() {
        document.getElementById('feedback-text').value = '';
        statusEl.textContent = '✓ Message sent to operator.';
        statusEl.style.color = '#28a745';
        btn.disabled = false;
        btn.textContent = 'Send Message';
        setTimeout(function() { statusEl.textContent = ''; }, 4000);
    })
    .catch(function() {
        statusEl.textContent = 'Error sending. Try again.';
        statusEl.style.color = '#dc3545';
        btn.disabled = false;
        btn.textContent = 'Send Message';
    });
}
