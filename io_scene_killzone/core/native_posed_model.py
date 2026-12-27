# SPDX-License-Identifier: GPL-3.0-or-later

"""Decode the skinned models of a level in the pose they start with.

The game plays an object's default clip from the start of the level. Many of
those clips are short and only put the object into the pose it then stays in,
such as an open door or a soldier who lies on the ground.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .core_format import CoreHeader
from .errors import CoreFormatError
from .native_animation_resource import (
    bind_native_animation,
    parse_native_animation_clips,
    sample_native_animation_pose,
)
from .native_core_sections import NativeCoreSection
from .native_skeleton import NativeSkeleton
from .native_skinned_model import (
    NativeLinkedStaticPart,
    NativeSkinnedResourceNode,
    decode_native_skinned_root,
    describe_native_skinned_root,
    parse_native_skinned_resources,
)

NativeMatrix4 = tuple[float, ...]


@dataclass(frozen=True, slots=True)
class NativePosedModel:
    model_token: int
    # 0 for a model in the resting pose of its Skeleton.
    animation_token: int
    pose_time: float
    repeats: bool
    skeleton: NativeSkeleton
    # Model space from bone space for each bone, for column vectors and stored
    # by rows. None is the resting pose.
    bone_matrices: tuple[NativeMatrix4, ...] | None
    leaves: tuple[NativeSkinnedResourceNode, ...]
    linked_parts: tuple[NativeLinkedStaticPart, ...]

    @property
    def material_tokens(self) -> set[int]:
        resources = [leaf.regular for leaf in self.leaves] + [
            leaf.regular for part in self.linked_parts for leaf in part.leaves
        ]
        return {
            record.material_id
            for resource in resources
            if resource is not None
            for record in resource.records
        }

    @property
    def triangle_count(self) -> int:
        resources = [leaf.regular for leaf in self.leaves] + [
            leaf.regular for part in self.linked_parts for leaf in part.leaves
        ]
        return sum(
            resource.triangle_count
            for resource in resources
            if resource is not None
        )


def parse_native_posed_models(
    header: CoreHeader,
    sections: tuple[NativeCoreSection, ...],
    corestream_data: bytes,
    wanted: Iterable[tuple[int, int]],
) -> tuple[NativePosedModel, ...]:
    """Decode the models named by pairs of model and default-clip tokens.

    A clip that repeats is shown at its start, any other at its end, where the
    game leaves it.
    """

    pairs = sorted(set(wanted))
    if not pairs:
        return ()
    objects = tuple(obj for section in sections for obj in section.objects)
    resources, objects_by_key = parse_native_skinned_resources(objects)
    animation_tokens = {animation for _, animation in pairs if animation}
    clips = {}
    if animation_tokens:
        _, decoded = parse_native_animation_clips(
            header, sections, corestream_data, tokens=animation_tokens
        )
        clips = {clip.object_id: clip for clip in decoded}

    models: dict[int, tuple] = {}
    result: list[NativePosedModel] = []
    for model_token, animation_token in pairs:
        if model_token not in models:
            matches = [
                node for node in resources if node.object_id == model_token
            ]
            if len(matches) != 1:
                raise CoreFormatError(
                    f"Skinned model token 0x{model_token:08X} resolves to "
                    f"{len(matches)} resources"
                )
            root = describe_native_skinned_root(matches[0], resources)
            skeleton, graph, linked_parts = decode_native_skinned_root(
                root,
                resources,
                objects_by_key,
                objects,
                corestream_data,
                header,
            )
            leaves = {node.key: node for node in graph}
            models[model_token] = (
                skeleton,
                tuple(leaves[key] for key in root.selected_leaf_keys),
                linked_parts,
            )
        skeleton, leaves, linked_parts = models[model_token]

        bone_matrices = None
        pose_time = 0.0
        repeats = False
        if animation_token:
            clip = clips.get(animation_token)
            if clip is None:
                raise CoreFormatError(
                    f"Default animation token 0x{animation_token:08X} names "
                    "no clip"
                )
            repeats = clip.playback_mode == 1
            pose = sample_native_animation_pose(
                clip,
                skeleton,
                bind_native_animation(clip, skeleton),
                0.0 if repeats else clip.duration,
            )
            pose_time = pose.sample_time
            bone_matrices = tuple(bone.global_matrix for bone in pose.bones)
        result.append(
            NativePosedModel(
                model_token=model_token,
                animation_token=animation_token,
                pose_time=pose_time,
                repeats=repeats,
                skeleton=skeleton,
                bone_matrices=bone_matrices,
                leaves=leaves,
                linked_parts=linked_parts,
            )
        )
    return tuple(result)
