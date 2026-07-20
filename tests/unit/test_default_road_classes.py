from roadlabel.domain.dto import DEFAULT_CLASSES


def test_acceptance_default_road_classes_are_complete_and_editable():
    assert [item.display_name for item in DEFAULT_CLASSES] == [
        "裂缝", "坑槽", "交通标志牌", "井盖", "道路标线", "护栏"
    ]
    assert all(item.enabled for item in DEFAULT_CLASSES)
    assert len({item.class_id for item in DEFAULT_CLASSES}) == 6
    assert len({item.name for item in DEFAULT_CLASSES}) == 6
