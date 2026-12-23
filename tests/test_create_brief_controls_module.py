"""The links from a story's words to the control they set."""
from node_helpers import WEB, run_commonjs


def test_a_control_link_leaves_the_help_mark_out_of_its_name():
    """The hint mark ("i") sits inside the label, so the links under a
    candidate read "Planet › Climatei" and "Land › Geological agei"."""
    html = run_commonjs(WEB / 'create-brief-controls.js', r'''
      const text = value => ({ textContent: value });
      const mark = { textContent: 'i', classList: { contains: name => name === 'hint-mark' } };
      const label = { childNodes: [text('Geological age'), mark], textContent: 'Geological agei' };
      const section = { dataset: { briefSection: 'land' } };
      const control = { id: 'brief-geology-age', getAttribute: () => null,
        labels: [{ querySelector: () => label }],
        closest: selector => selector === '.brief-section' ? section : null };
      const doc = { getElementById: id => id === control.id ? control : null };
      return api.links([{ control: control.id, label: 'geology' }], doc);
    ''')
    assert 'Land › Geological age</button>' in html
