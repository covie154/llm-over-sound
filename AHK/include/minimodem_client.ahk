#Requires AutoHotkey v2.0

MM_ReplyWindow(frames) {
    return MM_StartBudget + frames * MM_FrameTime + MM_Guard
}

class MM_LinkError extends Error {
}

class MM_Transport {
    __New(status) {
        this.status := status
        this.buffer := Buffer(MM_FrameBytes + 1)
    }

    Now() {
        return DllCall("GetTickCount64", "UInt64")
    }

    Pause(ms) {
        if ms > 0
            Sleep(ms)
    }

    Phase(text) {
        this.status.Text := text
        LogMessage("LINK", text)
        Sleep(1)
    }

    Send(wire, budget) {
        bytes := MM_Utf8(wire)
        return DllCall("minimodem_simple\minimodem_simple_send_v11",
            "Ptr", bytes.data, "Int", 50, "UInt", budget, "CDecl Int")
    }

    Receive() {
        age := 0
        size := DllCall("minimodem_simple\minimodem_simple_receive_v11",
            "Ptr", this.buffer, "Int", this.buffer.Size, "UInt*", &age, "CDecl Int")
        if size < 0
            throw MM_LinkError("Could not read the audio device.")
        if size == 0
            return false
        received := this.Now() - age
        try {
            return {frame: MM_Decode(this.buffer, size), at: received}
        } catch ValueError {
            return false
        }
    }
}

class MM_Client {
    __New(transport) {
        this.link := transport
    }

    Run(identity, fn, content) {
        burst := MM_Upload(identity, fn, content)
        this.link.Phase("Sending draft")
        uploaded := false
        Loop MM_Attempts {
            slot := this.Open(burst.wire, burst.count, 1)
            reply := this.ShortReply(slot, frame => frame["id"] == identity && (
                (frame["t"] == "ack" && frame["sum"] == burst.digest)
                || (frame["t"] == "status" && frame["state"] == "busy")))
            if reply && reply["t"] == "ack" {
                uploaded := true
                break
            }
        }
        if !uploaded
            throw Error("Upload failed after three attempts.")

        this.link.Phase("Waiting for report")
        ready := this.WaitReport(identity)
        if !ready
            throw Error("Timed out waiting for the report.")
        if ready["state"] == "unknown"
            throw Error("The backend no longer has this request.")

        this.link.Phase("Receiving report")
        Loop MM_Attempts {
            result := this.Fetch(identity, ready)
            if result
                return result
        }
        throw Error("Download failed after three attempts.")
    }

    Open(wire, sendFrames, replyFrames) {
        outcome := this.link.Send(wire, sendFrames * MM_FrameTime)
        if outcome == -4
            throw MM_LinkError("Playback could not be stopped. Restart the audio link.")
        started := this.link.Now()
        return {sent: outcome == 0, start: started,
            stop: started + MM_ReplyWindow(replyFrames)}
    }

    Next(slot, deadline) {
        while this.link.Now() < deadline {
            packet := this.link.Receive()
            if packet && packet.at >= slot.start && packet.at < deadline
                return packet
            this.link.Pause(Min(10, Max(0, deadline - this.link.Now())))
        }
        return false
    }

    ShortReply(slot, accept, limit := unset) {
        deadline := IsSet(limit) ? Min(limit, slot.stop) : slot.stop
        if slot.sent {
            while (packet := this.Next(slot, deadline)) {
                if accept(packet.frame) {
                    this.link.Pause(packet.at + MM_Guard - this.link.Now())
                    return packet.frame
                }
            }
        }
        this.link.Pause(slot.stop - this.link.Now())
        return false
    }

    WaitReport(identity) {
        deadline := this.link.Now() + MM_ReportWait
        poll := MM_Frame("poll", identity)
        missed := 0
        while this.link.Now() + MM_FrameTime + MM_ReplyWindow(1) <= deadline {
            slot := this.Open(poll, 1, 1)
            response := this.ShortReply(slot, frame => frame["id"] == identity
                && frame["t"] == "status" && frame["state"] != "busy", deadline)
            if !response {
                missed += 1
                if missed >= MM_Attempts
                    return false
            } else if response["state"] == "pending" {
                missed := 0
                this.link.Pause(Min(MM_PollInterval, Max(0, deadline - this.link.Now())))
            } else {
                return response
            }
        }
        return false
    }

    Fetch(identity, ready) {
        count := ready["n"], digest := ready["sum"]
        slot := this.Open(MM_Frame("get", identity, Map("n", count, "sum", digest)), 1, count + 1)
        assembly := MM_Assembly(count)
        if slot.sent {
            while (packet := this.Next(slot, slot.stop)) {
                frame := packet.frame
                if !(frame["id"] == identity)
                    continue
                if frame["t"] == "data" && assembly {
                    try {
                        assembly.Add(frame)
                    } catch ValueError {
                        assembly := false
                    }
                    continue
                }
                if frame["t"] != "end" || frame["n"] != count || !(frame["sum"] == digest)
                    continue

                this.link.Pause(packet.at + MM_Guard - this.link.Now())
                if !assembly
                    return false
                try {
                    result := assembly.Finish(digest)
                } catch ValueError {
                    return false
                }
                result["linkFailed"] := false
                if this.link.Now() < packet.at + MM_StartBudget {
                    code := this.link.Send(MM_Frame("ack", identity, Map("sum", digest)), MM_FrameTime)
                    result["linkFailed"] := code == -4
                }
                return result
            }
        }
        this.link.Pause(slot.stop - this.link.Now())
        return false
    }
}
