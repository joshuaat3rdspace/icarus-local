"""Read-only examples from an already public Icarus release.

Only the reviewed source hashes below may use this path. Never generate pins
from a private checkout or from an incoming message. A publication update
requires a new independent review of the public files.
"""
import hashlib

DIRECTORY = "icarus_refs"
COMMIT = "4643efc630435508f4ea1167393a68868e4b7cbb"
PUBLISHED = {
    "icarus/approval.py": "610bbeb2ffc6554472c31c7c239d713d6b8df68308eaa165c82bc3f6fcf8d47b",
    "icarus/cache_service.py": "a157c46213b32ff9a9622e1f6056fc4cc5dde7011ff69c1d8ff64dccf6bc9e21",
    "icarus/checks.py": "a9f74c79cf6b502517cb710aefbbaf7fd6cf67df0ba1398b10c64916669c1ac1",
    "icarus/chrome_host.py": "eb85640f36676c135333d963462939cff36a0d6f053055846e0a877b07d64074",
    "icarus/companion.py": "cc2713e32151b0b37b42b9fb73dc8c323deb1dedc6399b7090f05c02b4bd785a",
    "icarus/connectors.py": "2a57b0d8adf39f22c00cb4299f1c411703165ab7e5215cc71dd38964c69626e6",
    "icarus/download_summary.py": "15103db67a3b00782c3b1f1801af3680837929731756b4b1f22d270d84e5030d",
    "icarus/download_trash.py": "3714a834e6132c3f32a2f4c5934a32b943f3125183c630c611f77126b3206636",
    "icarus/evidence.py": "7d937e7ba23ffa27a425ef034365b7a46d8b45a3ec9dea116264ca9684b3ae93",
    "icarus/extension/page.js": "5690dde71731899a3389f35aed9a4364bf4304227d56a943a1e8f76db43e8571",
    "icarus/extension/panel.js": "5c6903a3e96f36493a8fa1e56ad9e1061174288656c5298c1599ef0ba73692a4",
    "icarus/extension/worker.js": "e64b1bfb32ee65d7366eb09e6d0b4806c420bd9e9cbcb3e5192b83c8eb6f4660",
    "icarus/icarus.py": "970ff6126c4857f96d5da9e6b923b51274f1dd06e6de4118af258dfe63613067",
    "icarus/linked_usage.py": "16f6b658099351dcd4eed46c304155e472b36ecb31fb372c9897edcad15a9894",
    "icarus/linq/assistant.py": "9cce170d869737aa52339cfe97f71b177befe6d0751dfe2d924f33929638e945",
    "icarus/linq/brain.py": "d3bcb602ecf985655187547cfb7acea940cb9626883c7436ae2a281c3fc81546",
    "icarus/linq/briefing.py": "71255a4bc13c4225723be485b0d1e0b27aeb45c8cdf71c1136ec773739f3d4f1",
    "icarus/linq/conversation.py": "08acddf0c7fc86855b561156f006a38620d73ef74c5775382734a0377e2afa35",
    "icarus/linq/desktop.py": "599c4a5ba952f7f890899e6d85e610ca3d0f70fcfa88d57ff0ed2c8b6c92d81c",
    "icarus/linq/diagnostics.py": "ce03d75edb1ab839183bff645fbc6bcf04cc6cdc0a13a96bb8a1ea6fb8f0a794",
    "icarus/linq/enroll.py": "a55ab9d0bf661833c1ee247466a318e812f71f8fcc433435f2e61bae089e0d4c",
    "icarus/linq/inbox.py": "97e1ff7704371a454494fba2e1b2918c6d3cb1cc9fbf0ff81a978a047ae9f0fa",
    "icarus/linq/intent_choice.py": "2fd1fd1a1248b49d34c840269bf1f0ce0788178845fa01bd7d6d50cca1eaa735",
    "icarus/linq/media_jobs.py": "9c3c35319663979857b04d1bd393284ae33201d08663dbbe2fb6d707f75718f8",
    "icarus/linq/natural.py": "ed9c443c093ffeace2eb5f56c0a14e91933df5a2f5fe0b0d78fb61b3e267fd01",
    "icarus/linq/organizer.py": "db717b77afeb7a3b66afc25ef50a605a6e99d798b20e21811b20224b7dd676d3",
    "icarus/linq/phone_store.py": "e872235006cf6863f1d270bdc9118b2e75dd43b2585c5fc509558ed571f2de47",
    "icarus/linq/project.py": "7f27f7f0d993c51ee73feac71e1976a7635d467987ffa99441309db9140958a7",
    "icarus/linq/provider.py": "078a845e15c20492928a3f3cc3678a2214f754ccd320979a667deec710a48e87",
    "icarus/linq/reading_context.py": "9ded8d9e4119ca7e6ce51f47c43051a2318b6ab532591c10b01217e28baf308b",
    "icarus/linq/relay.mjs": "891cbb4056876072b4e18d6cfb6079098ee0107ef479ece38c1a63929e03e4a2",
    "icarus/linq/relay_owner.py": "506629c5f721988a19178a5cc70c2d3691e93d4ec5684896de1e5337f8745622",
    "icarus/linq/requests_local.py": "4b6f8ea1607207ea09d9144cc07e00d33067d6d5bd1109ac68f7d525941d6ff3",
    "icarus/linq/research.py": "69fa9414955e956a5c7ef52540acb727d5aef3bce10106a01256f8ce9c0bfc82",
    "icarus/linq/review.py": "6cb86d22074c452893742c9608a0ec7bf288d80af8782bf3f0139165f55c9547",
    "icarus/linq/service.py": "1c40640fd9ad0009fa38e3c9b84087596a0c519606bf2fd1717359c5401e277c",
    "icarus/linq/standby.py": "26f55a6074027ebd92c11dd9a3afc4e87fbb53d495391c5806a42b93007d0d7e",
    "icarus/linq/suites.py": "5674416574790abc5f09a7e48aa79fc266c93b1b8b9bca8a17b834e2fff0d778",
    "icarus/linq/thread_chat.py": "88338daf7985480dab8653bbb8f08088aa16817c7264a404259e4d9d0ffaebda",
    "icarus/linq/transport.py": "48087b252862e2c8f6f99c86087faf274f3ee6f04dc332aea7e5fea0bfddf97f",
    "icarus/linq/verify_dialogue.py": "da48a12d66bd9ec367b2467d7d4bdb215b3b1bf7ad61e3072e1619ced2fac525",
    "icarus/linq/verify_followthrough.py": "2cd1fa5daf78b21093cd9181d75ae8515c308bd3371052743eaa5901ee6d39ea",
    "icarus/linq/verify_mac_chat.py": "fe50893e7e61c48c619f7110b698f740c23325d5eb81d445279df0738f6f8e46",
    "icarus/linq/worker.py": "50363a48ba4d7521e7f40dbc7dd75c19f5335f6a49eed5170c15954e06ff3f3e",
    "icarus/mac_ax.py": "c378805e4309fa58de4a569dc9a99dff3c3e370cb4f62b71d41713ae1b996b18",
    "icarus/mac_capture.py": "135c28eea28960db5fa7a227eec3d9c1ce9e5891c5d0da3f6a9210e42ff54a98",
    "icarus/mac_checks.py": "b7d181320946e778a61549591dd1a486ee0f9430326197f7e34e0c7c0554c057",
    "icarus/mac_status.py": "9ee1bf179e64ac7facee2b245ae030827b23981065b426253c47649be638236c",
    "icarus/maintenance.py": "e6b46b407ebe641c65131011d190c22ab49d713517af44db938901838870a841",
    "icarus/media.py": "6e72907588f800fbe3be7768ad3ab0215574527d021740e8d214134e999806ab",
    "icarus/mobile.py": "38cbfc5bffb988b69e72d646bfd258d08cf3a07b69fa545a4d872eb2840ba3b3",
    "icarus/runtime.py": "b018b5d3566f643df00440eba348c245b7c9bab69497b74b6d50e65cf03a3fca",
    "icarus/speech.py": "c079a1cd7dcc45c3c2ded48d49592938b6f8257791cd53402683411be7850749",
    "icarus/storage_audit.py": "bac867b835f8c79338c81b0e0c44e74feaa935538d231476821c39b48125d4ea",
    "icarus/terminal.py": "5ce3aa668bfa4529139dfc6ffd217fed5b330dbecfdfffeb57ae51564b694a14",
    "icarus/ultra.py": "30acb20283d8c3edec54b50cf6bff10f551f99de83b5eeb188b60bbe2f2f5069",
    "icarus/updater.py": "bcc3c98cb8801283494794165ab7c6255d60f27f74e735689ca044ce852a1a1b",
    "icarus/voice.py": "8b18740fbc3321c2187e00a70876ad105073e480fe9d4e3d755c3eda2b18e813",
    "icarus/web_proxy.py": "19a33a36ea13df6317b6ff9bc0778dd652b6a607b578cf47ad7845c917bff559",
}


def matches(name, data):
    return name in PUBLISHED and hashlib.sha256(data).hexdigest() == PUBLISHED[name]
