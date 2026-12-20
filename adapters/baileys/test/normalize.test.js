import assert from "node:assert/strict";
import test from "node:test";

import { extractButtonReply, maskId, normalizeMessage } from "../src/normalize.js";

const GROUP = "120363000000000000@g.us";
const SENDER_LID = "111222333444555@lid";
const SENDER_PN = "923001234567@s.whatsapp.net";

function groupMsg(overrides = {}) {
  return {
    key: { remoteJid: GROUP, id: "ABC123", fromMe: false, participant: SENDER_LID, participantAlt: SENDER_PN },
    message: { conversation: "hello AK" },
    messageTimestamp: 1700000000,
    ...overrides,
  };
}

test("group text message becomes a normalized event", () => {
  const event = normalizeMessage(groupMsg());
  assert.equal(event.event_type, "message");
  assert.equal(event.chat_id, GROUP);
  assert.equal(event.is_group, true);
  assert.equal(event.provider_message_id, "ABC123");
  assert.equal(event.text, "hello AK");
  assert.equal(event.timestamp, 1700000000);
});

test("phone-number ID is preferred and the LID is kept as alt", () => {
  const event = normalizeMessage(groupMsg());
  assert.equal(event.sender_id, SENDER_PN);
  assert.equal(event.sender_alt_id, SENDER_LID);
});

test("own messages are ignored (loop prevention)", () => {
  const msg = groupMsg();
  msg.key.fromMe = true;
  assert.equal(normalizeMessage(msg), null);
});

test("status broadcasts and empty messages are ignored", () => {
  const status = groupMsg();
  status.key.remoteJid = "status@broadcast";
  assert.equal(normalizeMessage(status), null);
  assert.equal(normalizeMessage({ key: { remoteJid: GROUP } }), null);
  assert.equal(normalizeMessage(null), null);
});

test("ephemeral wrapper is unwrapped", () => {
  const msg = groupMsg({ message: { ephemeralMessage: { message: { conversation: "wrapped hi" } } } });
  assert.equal(normalizeMessage(msg).text, "wrapped hi");
});

test("mentions and quoted sender come from contextInfo", () => {
  const msg = groupMsg({
    message: {
      extendedTextMessage: {
        text: "@AK what is RAG?",
        contextInfo: { mentionedJid: ["923496447225@s.whatsapp.net"], participant: "923111111111@s.whatsapp.net" },
      },
    },
  });
  const event = normalizeMessage(msg);
  assert.deepEqual(event.mentioned_ids, ["923496447225@s.whatsapp.net"]);
  assert.equal(event.quoted_sender_id, "923111111111@s.whatsapp.net");
});

test("personal chat message has is_group false", () => {
  const event = normalizeMessage({
    key: { remoteJid: SENDER_PN, id: "P1", fromMe: false },
    message: { conversation: "hi" },
  });
  assert.equal(event.is_group, false);
  assert.equal(event.sender_id, SENDER_PN);
});

test("media without caption has null text", () => {
  const event = normalizeMessage(groupMsg({ message: { imageMessage: { mimetype: "image/jpeg" } } }));
  assert.equal(event.text, null);
});

test("maskId keeps only the last 4 digits", () => {
  assert.equal(maskId("923001234567@s.whatsapp.net"), "***4567");
  assert.equal(maskId("923001234567:12@s.whatsapp.net"), "***4567");
  assert.equal(maskId(null), "unknown");
});

import { normalizeParticipantsUpdate } from "../src/normalize.js";

test("raw participant is kept for later message deletion", () => {
  assert.equal(normalizeMessage(groupMsg()).raw_participant, SENDER_LID);
});

test("a join becomes a member_joined event with phone numbers preferred", () => {
  const event = normalizeParticipantsUpdate({
    id: GROUP,
    author: "999@lid",
    authorPn: "923009999999@s.whatsapp.net",
    action: "add",
    participants: [{ id: "123@lid", phoneNumber: "923001111111@s.whatsapp.net" }, "923002222222@s.whatsapp.net"],
  });
  assert.equal(event.event_type, "member_joined");
  assert.equal(event.is_group, true);
  assert.equal(event.actor_id, "923009999999@s.whatsapp.net");
  assert.deepEqual(event.participants, ["923001111111@s.whatsapp.net", "923002222222@s.whatsapp.net"]);
});

test("leave maps to member_left and unknown actions are ignored", () => {
  assert.equal(normalizeParticipantsUpdate({ id: GROUP, action: "remove", participants: [] }).event_type, "member_left");
  assert.equal(normalizeParticipantsUpdate({ id: GROUP, action: "modify", participants: [] }), null);
});

import { detectMessageType } from "../src/normalize.js";

test("message types: sticker, gif, text, media and group status", () => {
  assert.equal(normalizeMessage(groupMsg({ message: { stickerMessage: {} } })).message_type, "sticker");
  assert.equal(normalizeMessage(groupMsg({ message: { videoMessage: { gifPlayback: true } } })).message_type, "gif");
  assert.equal(normalizeMessage(groupMsg({ message: { videoMessage: {} } })).message_type, "video");
  assert.equal(normalizeMessage(groupMsg()).message_type, "text");
  assert.equal(detectMessageType({ groupStatusMentionMessage: {} }), "group_status");
  assert.equal(detectMessageType({ somethingNew: {} }), "other");
});
test("the sender's WhatsApp profile name is forwarded, never used as identity", () => {
  assert.equal(normalizeMessage(groupMsg({ pushName: "Ali Khan" })).sender_name, "Ali Khan");
  assert.equal(normalizeMessage(groupMsg()).sender_name, null);
  const event = normalizeMessage(groupMsg({ pushName: "Owner" }));
  assert.equal(event.sender_id, SENDER_PN); // the name changes nothing about who sent it
});

test("a reply carries the quoted message id, kind and a short piece of its text", () => {
  const msg = groupMsg({
    message: {
      extendedTextMessage: {
        text: "isne kya kaha?",
        contextInfo: { stanzaId: "Q1", participant: SENDER_LID, quotedMessage: { conversation: "original words" } },
      },
    },
  });
  const event = normalizeMessage(msg);
  assert.equal(event.quoted_message_id, "Q1");
  assert.equal(event.quoted_type, "text");
  assert.equal(event.quoted_text, "original words");
  assert.equal(event.quoted_sender_id, SENDER_LID);
});

test("a reply to a picture or a voice note says what kind of message it was", () => {
  const reply = (quotedMessage) =>
    normalizeMessage(
      groupMsg({ message: { extendedTextMessage: { text: "AK?", contextInfo: { stanzaId: "Q2", quotedMessage } } } }),
    );
  const image = reply({ imageMessage: { caption: "my cat", mimetype: "image/jpeg" } });
  assert.equal(image.quoted_type, "image");
  assert.equal(image.quoted_text, "my cat");
  const voice = reply({ audioMessage: { mimetype: "audio/ogg", ptt: true } });
  assert.equal(voice.quoted_type, "audio");
  assert.equal(voice.quoted_text, null);
  assert.equal(reply({ stickerMessage: {} }).quoted_type, "sticker");
});

test("a very long quoted text is cut to 500 characters", () => {
  const long = "x".repeat(5000);
  const msg = groupMsg({
    message: { extendedTextMessage: { text: "hm", contextInfo: { stanzaId: "Q3", quotedMessage: { conversation: long } } } },
  });
  assert.equal(normalizeMessage(msg).quoted_text.length, 500);
});

test("media facts are forwarded without the file itself", () => {
  const voice = normalizeMessage(
    groupMsg({ message: { audioMessage: { mimetype: "audio/ogg; codecs=opus", fileLength: 12345, seconds: 7, ptt: true } } }),
  );
  assert.equal(voice.message_type, "audio");
  assert.equal(voice.media_mimetype, "audio/ogg; codecs=opus");
  assert.equal(voice.media_size, 12345);
  assert.equal(voice.media_seconds, 7);
  assert.equal(voice.is_voice_note, true);
  assert.equal(voice.media_animated, false);

  const sticker = normalizeMessage(groupMsg({ message: { stickerMessage: { mimetype: "image/webp", isAnimated: true } } }));
  assert.equal(sticker.media_animated, true);
  assert.equal(sticker.is_voice_note, false);

  const gif = normalizeMessage(groupMsg({ message: { videoMessage: { mimetype: "video/mp4", gifPlayback: true } } }));
  assert.equal(gif.media_animated, true);

  const image = normalizeMessage(
    groupMsg({ message: { imageMessage: { mimetype: "image/jpeg", fileLength: { toNumber: () => 99 }, caption: "hi" } } }),
  );
  assert.equal(image.media_size, 99); // a protobuf Long number works too
  assert.equal(image.text, "hi");

  const audioFile = normalizeMessage(groupMsg({ message: { audioMessage: { mimetype: "audio/mpeg" } } }));
  assert.equal(audioFile.is_voice_note, false);
});

test("a plain text message has no media facts", () => {
  const event = normalizeMessage(groupMsg());
  assert.equal(event.media_mimetype, undefined);
  assert.equal(event.media_size, undefined);
  assert.equal(event.quoted_message_id, undefined);
});

test("a tap on a quick-reply button becomes the command text behind it", () => {
  const tap = groupMsg({
    message: {
      interactiveResponseMessage: {
        nativeFlowResponseMessage: { name: "quick_reply", paramsJson: JSON.stringify({ id: "!more", display_text: "More 5 Files" }) },
      },
    },
  });
  const event = normalizeMessage(tap);
  assert.equal(event.text, "!more");
  assert.equal(event.provider_message_id, "ABC123"); // the tap itself can get the ✅
});

test("classic and template button taps work too, but only command words are accepted", () => {
  assert.equal(extractButtonReply({ buttonsResponseMessage: { selectedButtonId: "!stop" } }), "!stop");
  assert.equal(extractButtonReply({ templateButtonReplyMessage: { selectedId: "!more" } }), "!more");
  assert.equal(extractButtonReply({ buttonsResponseMessage: { selectedButtonId: "hello" } }), null);
  assert.equal(extractButtonReply({ buttonsResponseMessage: { selectedButtonId: "!kick @someone" } }), null);
  assert.equal(
    extractButtonReply({ interactiveResponseMessage: { nativeFlowResponseMessage: { paramsJson: "not json" } } }),
    null,
  );
  assert.equal(extractButtonReply({ conversation: "hi" }), null);
});