const chatConfig = window.BLOGHUB_CHAT;
const socket = io();
const messagesElement = document.getElementById('chatMessages');
const form = document.getElementById('chatForm');
const input = document.getElementById('messageInput');
const callOverlay = document.getElementById('callOverlay');
const callTitle = document.getElementById('callTitle');
const localVideo = document.getElementById('localVideo');
const remoteVideo = document.getElementById('remoteVideo');
const endCallButton = document.getElementById('endCall');

let peerConnection = null;
let localStream = null;
let activeCallType = 'video';

socket.emit('join', {conversation_id: chatConfig.conversationId});

form.addEventListener('submit', (event) => {
  event.preventEvent && event.preventEvent();
});
form.onsubmit = (event) => {
  event.preventDefault();
  const body = input.value.trim();
  if (!body) return;
  socket.emit('send_message', {conversation_id: chatConfig.conversationId, body});
  input.value = '';
};

socket.on('new_message', (message) => {
  const element = document.createElement('div');
  element.className = `message ${message.sender_id === chatConfig.currentUserId ? 'mine' : ''}`;
  const safeBody = document.createElement('p');
  safeBody.textContent = message.body;
  const time = document.createElement('time');
  time.textContent = message.created_at;
  element.append(safeBody, time);
  messagesElement.appendChild(element);
  messagesElement.scrollTop = messagesElement.scrollHeight;
});

const rtcConfig = {
  iceServers: [
    {urls: 'stun:stun.l.google.com:19302'},
    {urls: 'stun:stun1.l.google.com:19302'}
  ]
};

function createPeerConnection() {
  peerConnection = new RTCPeerConnection(rtcConfig);
  localStream.getTracks().forEach(track => peerConnection.addTrack(track, localStream));
  peerConnection.onicecandidate = ({candidate}) => {
    if (candidate) {
      socket.emit('ice_candidate', {
        recipient: chatConfig.recipientId,
        candidate
      });
    }
  };
  peerConnection.ontrack = ({streams}) => {
    remoteVideo.srcObject = streams[0];
  };
}

async function startCall(type) {
  activeCallType = type;
  try {
    localStream = await navigator.mediaDevices.getUserMedia({
      audio: true,
      video: type === 'video'
    });
  } catch (error) {
    alert('Camera or microphone access was denied.');
    return;
  }
  localVideo.srcObject = localStream;
  callOverlay.hidden = false;
  callTitle.textContent = `Calling with ${type === 'video' ? 'video' : 'voice'}…`;
  createPeerConnection();
  const offer = await peerConnection.createOffer();
  await peerConnection.setLocalDescription(offer);
  socket.emit('call_offer', {
    recipient: chatConfig.recipientId,
    sender: chatConfig.currentUserId,
    type,
    sdp: offer
  });
}

document.getElementById('voiceCall').addEventListener('click', () => startCall('voice'));
document.getElementById('videoCall').addEventListener('click', () => startCall('video'));

socket.on('call_offer', async (data) => {
  activeCallType = data.type;
  const accept = confirm(`Incoming ${data.type} call. Accept?`);
  if (!accept) {
    socket.emit('call_end', {recipient: data.sender});
    return;
  }
  try {
    localStream = await navigator.mediaDevices.getUserMedia({audio: true, video: data.type === 'video'});
  } catch (error) {
    alert('Camera or microphone access was denied.');
    return;
  }
  localVideo.srcObject = localStream;
  callOverlay.hidden = false;
  callTitle.textContent = `In ${data.type} call`;
  createPeerConnection();
  await peerConnection.setRemoteDescription(new RTCSessionDescription(data.sdp));
  const answer = await peerConnection.createAnswer();
  await peerConnection.setLocalDescription(answer);
  socket.emit('call_answer', {
    recipient: data.sender,
    sender: chatConfig.currentUserId,
    sdp: answer
  });
});

socket.on('call_answer', async (data) => {
  if (!peerConnection) return;
  await peerConnection.setRemoteDescription(new RTCSessionDescription(data.sdp));
  callTitle.textContent = `In ${activeCallType} call`;
});

socket.on('ice_candidate', async (data) => {
  if (peerConnection && data.candidate) {
    await peerConnection.addIceCandidate(new RTCIceCandidate(data.candidate));
  }
});

function endCall() {
  socket.emit('call_end', {recipient: chatConfig.recipientId});
  if (peerConnection) peerConnection.close();
  if (localStream) localStream.getTracks().forEach(track => track.stop());
  peerConnection = null;
  localStream = null;
  callOverlay.hidden = true;
  remoteVideo.srcObject = null;
  localVideo.srcObject = null;
}

endCallButton.addEventListener('click', endCall);
socket.on('call_end', () => {
  if (peerConnection) peerConnection.close();
  if (localStream) localStream.getTracks().forEach(track => track.stop());
  peerConnection = null;
  localStream = null;
  callOverlay.hidden = true;
  remoteVideo.srcObject = null;
  localVideo.srcObject = null;
});

messagesElement.scrollTop = messagesElement.scrollHeight;
