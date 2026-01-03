// handler.js - Evidence Verifier Agent Skill
// Calls the Evidence AI sidecar to verify if a quote is from an indexed document.

module.exports.runtime = {
    handler: async function ({ text, title }) {
        const callerId = `${this.config.name}-v${this.config.version}`;
        try {
            this.introspect(`${callerId}: Verifying quote against Merkle index...`);
            this.logger(`${callerId}: text="${text.substring(0, 50)}...", title="${title}"`);

            // Call the sidecar API (uses internal Docker network name 'evidence_sidecar')
            const response = await fetch("http://evidence_sidecar:8080/evidence/verify-text", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ text, title })
            });

            if (!response.ok) {
                const errorText = await response.text();
                this.logger(`${callerId}: Sidecar error: ${response.status} - ${errorText}`);
                return `The Evidence Verifier returned an error: ${response.status}. Please ensure the document "${title}" is indexed.`;
            }

            const result = await response.json();

            if (result.verified) {
                return `✅ **VERIFIED**: The quote "${text.substring(0, 60)}..." is a verified verbatim match from the document "${title}". Merkle Root: ${result.merkle_root ? result.merkle_root.substring(0, 16) + '...' : 'N/A'}`;
            } else {
                return `⚠️ **UNVERIFIED**: The quote could not be matched to the Merkle index. Reason: ${result.message}`;
            }
        } catch (e) {
            this.logger(`${callerId} failed: ${e.message}`);
            return `The Evidence Verifier failed to run. Error: ${e.message}`;
        }
    }
};
