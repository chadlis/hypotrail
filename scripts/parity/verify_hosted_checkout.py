"""Verify the reviewed public closure for a hosted parity component."""

import argparse
from pathlib import Path
import re
import subprocess
import sys


PROFILES = {
    "468": (
        "tabular-framing",
        {
            "README.md": "c49c79527b1f44af956566b52bcdb7f681827186",
            "docs/handbook/chapters/22-tabular-regression-track.html": "95cefe6d334346d37ed3c614f4098f0bb248b666",
            "docs/handbook/handbook.html": "15b2257459ed4a49be36fff4643c7c0ddf9347b8",
            "examples/auto_mpg/workload.json": "819668fd1fc79271feb3c9394e4f739d5e648026",
            "scripts/parity/port_content.py": "efc4ec799ae3d3e034404a186bca9ef5c0fb4a9e",
            "src/hypotrail/cli.py": "60f7141f7e292289c95373f5e2982afbbe4d89f9",
            "src/hypotrail/core/cite.py": "3ebe8571594712aa490e1d1ffdfd9d64bb206e17",
            "src/hypotrail/core/explorations.py": "28340dc5ec79d8e17157b6d2743675692c3ea9da",
            "src/hypotrail/core/journey.py": "07b1a5b480a64f3d93d3e188188123060f051919",
            "src/hypotrail/core/study_write.py": "dbbc08713807a8f30897e4e5a621d2e036f5ba44",
            "src/hypotrail/core/write_journal.py": "37128bc892a346bd90c8db7245001a9aa9312127",
            "src/hypotrail/ml/tabular/exploration_records.py": "88681d84c963df88b5350a1c872c2daa33580518",
            "src/hypotrail/ml/tabular/explore.py": "2314f30453bca87cf95b8f60ae1d0a97776fc5c7",
            "src/hypotrail/ml/tabular/journey.py": "b869e41945cd1616a8a88a5ca99760cd194abb22",
            "src/hypotrail/ml/tabular/journey/slots.json": "48700f7d07193974e09f4bf6fadbd7203184b2ca",
            "src/hypotrail/ml/tabular/journey/step_order.json": "d87d4e4da1f89573b7919ae06efc870db44aab8d",
            "src/hypotrail/ml/tabular/journey/texts.json": "72bb4e6145ba17c02cdf39fe4c94b2e1070599be",
            "src/hypotrail/ml/tabular/preparation_rules.py": "a5545c825ef6bd2fa0922efd73190aac84fd9448",
            "src/hypotrail/ml/tabular/quality_fold.py": "78e31cda3f2e34a158c563085eba72e2b0acc97b",
            "src/hypotrail/ml/tabular/study.py": "24e01929e46e05c2b2408e610923b35dd0f7b7cb",
            "src/hypotrail/ml/tabular/workload.schema.json": "5e043faa9b8eafc45dc050462fcf1c02c1f02c1a",
            "tests/test_cite.py": "6abb9f98d7a71bd92051d434d727852489c72703",
            "tests/test_decide_journey.py": "a6862877afbd3cd3b93a16d5681552a5701b28c4",
            "tests/test_explore.py": "defc26dbf0d950d2b423b0fbca3fae677a968aae",
            "tests/test_journey_advance.py": "b7d2a0feea06756feb0c17f43ff0bda12acb3bf0",
            "tests/test_journey_answer.py": "fe5a8a2dd0ed27dedc7d23177324b3565d664005",
            "tests/test_journey_read.py": "2888c7b11ce9095073273daaa0817f9eab4c838e",
            "tests/test_parity_walk.py": "f1f0e65cbbf1b72bd47a31eeab76982f2d682aab",
            "tests/test_study_write_contract.py": "68c3836baf3d62e5df14fd4a3c85b0805f806a67",
            "tests/test_tabular_criterion_pause.py": "d6ac54041fe7559f7df4820242498bb34ae09bd4",
            "tests/test_tabular_error_metric_pause.py": "a5abab501a320ca92b57a527c0a305e46de13ce7",
            "tests/test_tabular_feature_availability.py": "13b1fe18a5da02cdadbf3e3fd3beb854d535200b",
            "tests/test_tabular_init.py": "5a99f652e1114a805fd54990cdbcc9eca30bde8b",
            "tests/test_tabular_journey_slots.py": "2bf521485b399a443d27539a5ed797c73c7ea78b",
            "tests/test_tabular_prediction_time.py": "8fb6810e67c7958f8f8a294305412c06c2cc7322",
            "tests/test_tabular_quality_fold.py": "f8e09e4f0968be62341e13356f99a69d0bf60c9c",
            "tests/test_tabular_split_pause.py": "fe57268c83782b5dbc14d06628c2c785312c0ccb",
            "tests/test_tabular_step_order.py": "12800c7465fe955f5c730a7e65db4769130f8729",
        },
    ),
    "463": (
        "tabular-final",
        {
            "README.md": "964d7f584919b2b81c7263267a1c33bda2c56848",
            "clients/vscode/run-tool.contract.md": "30363db1d9d0e2132bee4c597fe810ca1eaf94fa",
            "clients/vscode/src/tools.ts": "fd896f14bebc991d6e73bd7c50ff963a5707c8e2",
            "clients/vscode/test/tools-final-test.test.ts": "36e5f1bc40fdd12656ebe93a57fc055debcecd3b",
            "clients/vscode/test/tools-registration.test.ts": "4adbc24b3af09d6e3ab62a63ab16df1547af30c7",
            "clients/vscode/test/vscode-stub.ts": "ce4e563f3a45a8d19ead5b34077cb5df25050c43",
            "docs/adr/0004-panel-cli-contract.md": "e4c794530d38840e529e8566a6138fef177cc2e1",
            "docs/adr/0006-where-a-human-act-happens.md": "9d0671d93d679296c443dd92913e14d8240f8b63",
            "src/hypotrail/cli.py": "a731fe1399737e5e91509aa0b05e1efa94bf2392",
            "src/hypotrail/core/comparison.py": "2c8aaf6c6f21c0e3458f14d477268e90df70c263",
            "src/hypotrail/core/decisions.py": "f80afc0d018dc199c947029aee6933eff48ef557",
            "src/hypotrail/ml/run.py": "42e3e280cf2ca8a8999235657c952e9bd84e711e",
            "src/hypotrail/ml/tabular/assess.py": "a4b6e9406ae596596fc97f8cccd33cadc1ce9864",
            "src/hypotrail/ml/tabular/comparison.py": "a37e5ad2d7e56ef528f7c0dfcf7495c000e17866",
            "src/hypotrail/ml/tabular/development.py": "97a4c45d378e98fcb124c8ec14a2959b00bc71c6",
            "src/hypotrail/ml/tabular/final_test.py": "8f71fe1bee12722df8a4f9bf738565eee956ea5f",
            "src/hypotrail/ml/tabular/run.py": "b7858011cd9d012341c1996971370e9882eda928",
            "tests/test_final_test_gate.py": "2cbf3557ce500587e8d43c12d45381d6438139c9",
        },
    ),
    "461": (
        "tabular-previews",
        {
            "README.md": "e8e6e810899a401d67540cb74f945c9c377c96f7",
            "docs/handbook/chapters/22-tabular-regression-track.html": "6e5d80ca25710bbd7d8515ebcc5bdb88debab20d",
            "docs/handbook/handbook.html": "5e8af5e9e733b7e0920890add0bf92dc19463493",
            "scripts/parity/port_content.py": "c2f7789d15b4fc6d415f6ad0eedfa971101c3727",
            "src/hypotrail/cli.py": "44e7c4d381f87e1a90570edfb27212d7e65622c6",
            "src/hypotrail/core/decisions.py": "cdbeeb87fe066fa356eb68026d26c82bbc117b6f",
            "src/hypotrail/core/explorations.py": "f70adbc499739448e7d7f8fb4f4ef2cbb1237aa8",
            "src/hypotrail/core/journey.py": "7a83658dece494de8b8c1d93db22a4c2c6c87b3a",
            "src/hypotrail/core/journey_words.py": "26beee743f46b56be5fe5d1c11b2ff185465099a",
            "src/hypotrail/ml/tabular/configuration.py": "87c58a645ff99e8d54a3f0324a7000405a5dfef1",
            "src/hypotrail/ml/tabular/diagnostics.py": "16e2d4923789d1a34def129a068a4fd4177ea020",
            "src/hypotrail/ml/tabular/exploration_records.py": "3a4f624eee68e618fc7dc950836aae7a16398251",
            "src/hypotrail/ml/tabular/families.py": "f7eff02a7db122f1fadefc7a05127375f50ca97e",
            "src/hypotrail/ml/tabular/fold_preparation.py": "35d90786e2bd41481bc10dff57a984983e8d2db2",
            "src/hypotrail/ml/tabular/journey.py": "aee61b65290c3d4acc6389763727bdec03892689",
            "src/hypotrail/ml/tabular/journey/texts.json": "0fc3de59e5cc7a714efe9266b01b8c64714ece1e",
            "src/hypotrail/ml/tabular/run.py": "dabb66e00ceae9d3b346bd00dd77689679616972",
            "src/hypotrail/ml/tabular/variants.py": "853f7244ba19a91bd3326b0c14c3ce2aafbf0aac",
            "tests/test_exploration_citations.py": "81a1b5ec1a1783b754d8a516bfaa38faf1cf4db4",
            "tests/test_parity_texts.py": "616e75222f3ab04d9f0a6a549142140a19271dc4",
            "tests/test_tabular_fold_preparation.py": "98b982a6f8056a7c24ca83811484c2cfddfd58b6",
            "tests/test_tabular_journey_choices.py": "d76c25064db9770330f7f4bd5733651eaba6316a",
            "tests/test_tabular_preparation_provenance.py": "efeaee67a534481b9e70dd4aedf99e38f82cb914",
            "tests/test_tabular_variants.py": "0840007d12a249e7adff417e724141eaa689fb08",
        },
    ),
    "421": (
        "tabular-comparison",
        {
            "README.md": "62b126560dfab20bfe09f9ab552c89a51ccf5ae8",
            "docs/handbook/chapters/07-comparison.html": "75c3a72600713f5d0bcdf51c70509c7a28f222dd",
            "docs/handbook/chapters/22-tabular-regression-track.html": "fab89ca66340192f78c1d8978f64532ab9daa153",
            "docs/handbook/handbook.html": "210257b813850fdd32d1bcad0316130de88c9c83",
            "src/hypotrail/cli.py": "072614ae5639d2babc2d7ac4acf4b3f49255a153",
            "src/hypotrail/core/artifacts.py": "d8d5286c3a44c9b699b0f85b14b0142736689846",
            "src/hypotrail/core/comparison.py": "8adb3bbfd135c2d0c072f031c9297781a466abce",
            "src/hypotrail/core/contracts.schema.json": "fb065af5deba2f8f5c781fe93c0f17abb66e7168",
            "src/hypotrail/ml/tabular/assess.py": "3ba060929788afa4343a25e68346c96f6953cc45",
            "src/hypotrail/ml/tabular/comparison.py": "6702a66e927474ddaaefbc5d88ba00e87493b364",
            "src/hypotrail/ml/tabular/intervals.py": "aefb5eb98daec2f01a2f7b4bbca6d2571b986dd9",
            "tests/_order_inventory.py": "fea2bfc0189159e5eebae22e1a9b69f9ccb75fd4",
            "tests/test_contracts.py": "1fb651ac37a452cee2f0eb04ba60146d1220840b",
            "tests/test_handbook.py": "89f972f076eb52a290a10e6ea47cd68cef12b3c9",
            "tests/test_tabular_comparison.py": "9eb722080036cf84d849b416c31c41b1c0b6d83d",
            "tests/test_tabular_init.py": "35a1c399a68d8981ede8db23827d6e1acaaa3694",
            "tests/test_tabular_intervals.py": "8912ef6eee536ed7a11c9bde103634e5c0423c79",
        },
    ),
    "420": (
        "tabular-ebm",
        {
            "README.md": "ee19abe84505760ca3333c5c538c922525ab30ca",
            "docs/handbook/chapters/22-tabular-regression-track.html": "69b784afecff688b82b6ff445399c141c9ec763c",
            "docs/handbook/handbook.html": "0097d7652428ed39eab84d88e14ed38bd07e0664",
            "pyproject.toml": "5e3e73fbf7ed4720e32fc882e04cb95ed1e1f966",
            "src/hypotrail/ml/tabular/configuration.py": "8fe9da0bfef7e46234111dbeafef9758f9b95fa5",
            "src/hypotrail/ml/tabular/families.py": "0806b40e1687452f52155d7563043b1d178fa6eb",
            "src/hypotrail/ml/tabular/run.py": "e4bd72b6846082b098bbbb2291a139286f734d42",
            "src/hypotrail/ml/tabular/variants.py": "48ee021b376bd9a8451a8d3805acc329d5d4ffe8",
            "tests/test_architecture.py": "aeda1f7b2f71fe7651a443941205520a15317d0c",
            "tests/test_environment.py": "f99f5545c07593d191994b03294b73c1dc1c601e",
            "tests/test_library_boundary.py": "cb54741556d0ff0ec0d3534021d0b703e357042d",
            "tests/test_tabular_families.py": "0f30249eece73b127887ff09d308d4a692f6e598",
            "tests/test_tabular_run.py": "d867df22026dd9d07802527df6adf5e80c5a033e",
            "tests/test_tabular_variants.py": "88e3b3b42422c4308912e369ee81cb8c8a066c7e",
            "uv.lock": "60b78299d9376b59ef468c5d7db3fca721bc700a",
        },
    ),
    "418": (
        "tabular-diagnostics",
        {
            "examples/auto_mpg/workload.json": "986e0c6c009c8926a651cb487a525dec8572089c",
            "src/hypotrail/ml/tabular/assess.py": "a4dee2078e981295fec82cfeb58570a2bb39a6e5",
            "src/hypotrail/ml/tabular/development.py": "218f08ae46923cbb8824e5a72f07a1fa252d249b",
            "src/hypotrail/ml/tabular/diagnostics.py": "28ddfe63fbb148584cf081011709e0a290760d71",
            "tests/test_tabular_diagnostics.py": "1edd8fa1cfedb11d15e8b7d9ad767287c6834883",
        },
    ),
    "405": (
        "tabular-development",
        {
            "README.md": "5724b16683c6873b4d484b1a22e088794cad7c6d",
            "docs/handbook/chapters/22-tabular-regression-track.html": "8ee70efe3a30503cd087fc387d146839395bc6b7",
            "docs/handbook/handbook.html": "1bc9935c39115c806855cf573d0bc20f739ea6be",
            "examples/auto_mpg/workload.json": "39fbb28f76a54990edfab256319e97ad597bbfcd",
            "src/hypotrail/ml/assess.py": "768bc3eb960f93a53c0f5ad5ad74cc1fcda6b787",
            "src/hypotrail/ml/run.py": "c410852d4f0fa649f9deae15fad4931cc63dd58b",
            "src/hypotrail/ml/tabular/assess.py": "e2851c084999c9401be8b901bc20923d65d1b160",
            "src/hypotrail/ml/tabular/configuration.py": "422954cce8a1f070ff4b7b7d4eca92848318864f",
            "src/hypotrail/ml/tabular/development.py": "b037d5e6f91c9995fe4488f41b9efaa5093415f4",
            "src/hypotrail/ml/tabular/run.py": "4a041e60c5177259318ed9375044c829e6f58a1f",
            "src/hypotrail/ml/tabular/workload.schema.json": "ee016dd2a24acfde0da0d86c5086d6b77cf4924d",
            "tests/test_parity_tabular_development.py": "152e19fdf45ba217fca7c2ceb18ef528e9175493",
            "tests/test_tabular_init.py": "11744170f2084fd54a8538bfa3d00d4b80e6bb73",
            "tests/test_tabular_run.py": "ded59d6ed4732e5d2d04e8d1e7f57a9d429ce9fd",
        },
    ),
    "393": (
        "cli-discover",
        {
            "README.md": "d6d7f732b96f51d072e01592de8c081f762b8dec",
            "clients/vscode/contract.json": "4f82c86a87df7031782692de7f3ed51d3b6a6d26",
            "docs/handbook/chapters/04-study-and-attempts.html": "60471e73a572e901e2e489b54230c7c175579e19",
            "docs/handbook/chapters/22-tabular-regression-track.html": "b6564c94d5b69c23229f46fde9ee293065749309",
            "docs/handbook/handbook.html": "49f90a3e49d4ce24f5b2b5bf15364571b9abf693",
            "src/hypotrail/cli.py": "9ca37617e56d2b0172edcc6f48c4000d5a6c1a97",
            "src/hypotrail/ml/tabular/journey.py": "6cd79cb84df217f7e7515fd77c3e27c7374c9399",
            "tests/test_handbook.py": "74e1281231d49a745b6adb6b9bce6a4adf01ae29",
            "tests/test_journey_read.py": "9455e4041d178cca0956a62c5ec4aca2a974ab06",
            "tests/test_order_probe.py": "7bd791aa659a084f294b6a254f0b411d950c29f6",
            "tests/test_study_write_contract.py": "ca75e31d355f86ec3d2c5a8e6ef50b5677ae30f7",
            "tests/test_workload_resolution.py": "efb8e8d4193cfc51eeb532b299672b646da06fed",
        },
    ),
    "383": (
        "projector",
        {
            "clients/vscode/test/reference-project.test.ts": "aa2967147fc475d007202df3ad330e1278be55a8",
            "docs/parity/README.md": "0f04acedefbd366ebacc815de5a26e985b7f0858",
            "scripts/parity/project_reference.cjs": "2869963f76361140bdfe8232419beeb392934ea8",
        },
    ),
    "379": (
        "assignment",
        {
            "docs/adr/0011-the-tabular-regression-track.md": "7b58d0b50a8ca5ad976240b90c2330cf1682a463",
            "docs/handbook/chapters/22-tabular-regression-track.html": "ca30461071355a6bfae34c9b68921101183faaac",
            "docs/handbook/handbook.html": "bac7ed23152666dbf00464a303e93a801e3eebb9",
            "examples/auto_mpg/workload.json": "4e2cb5e1b56c81cee5697413071cde66589ab0ac",
            "src/hypotrail/ml/tabular/__init__.py": "658adf1d63d43211da767d24db009409b8dc6476",
            "src/hypotrail/ml/tabular/memberships.py": "b9dbecb0b6c01eb76aac5e30506484370f14ad29",
            "src/hypotrail/ml/tabular/workload.schema.json": "1650af3ff0117ba59b4e2cbe043e5d79f3d85a01",
            "tests/test_tabular_declaration.py": "c085b08ee28e626740ace1f0398bafb6aa31e13f",
        },
    ),
}
_SHA = re.compile(r"[0-9a-f]{40}")


def git(candidate, *args):
    return subprocess.run(
        ["git", "-C", str(candidate), *args],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30,
    ).stdout


def verified_profile(candidate: Path, base_sha: str, head_sha: str, pull: str) -> str:
    """Use a reviewed profile only with the exact same-repository checkout."""
    if pull not in PROFILES or not _SHA.fullmatch(base_sha) or not _SHA.fullmatch(head_sha):
        raise ValueError("Hosted candidate is not admitted")
    name, files = PROFILES[pull]
    if git(candidate, "rev-parse", "HEAD").decode().strip() != head_sha:
        raise ValueError("Hosted candidate checkout is not exact")
    git(candidate, "merge-base", "--is-ancestor", base_sha, head_sha)
    diff = git(candidate, "diff", "--name-only", "--no-renames", "--no-ext-diff", "-z", base_sha, head_sha, "--")
    if set(diff.split(b"\0")) != {b"", *(path.encode() for path in files)}:
        raise ValueError("Hosted candidate scope is not reviewed")
    for path, digest in files.items():
        expected = f"100644 blob {digest}\t{path}\0".encode()
        if git(candidate, "ls-tree", "-z", head_sha, "--", path) != expected:
            raise ValueError("Hosted candidate tree differs from the reviewed files")
        file = candidate / path
        if file.is_symlink() or not file.is_file():
            raise ValueError("Hosted candidate working file is unavailable")
        if git(candidate, "hash-object", "--no-filters", "--", path).decode().strip() != digest:
            raise ValueError("Hosted candidate working bytes differ from the reviewed files")
    return name


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("base_sha")
    parser.add_argument("head_sha")
    parser.add_argument("pull")
    args = parser.parse_args()
    try:
        print(verified_profile(args.candidate, args.base_sha, args.head_sha, args.pull))
    except (ValueError, OSError, subprocess.SubprocessError):
        print("Hosted candidate verification failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
