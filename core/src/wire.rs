//! Little-endian, length-prefixed encoding shared with `pkg/restate/wire.blood`.

#[derive(Debug, PartialEq, Eq)]
pub struct Malformed;

pub type Result<T> = std::result::Result<T, Malformed>;

pub struct Reader<'a>(&'a [u8]);

impl<'a> Reader<'a> {
    pub fn new(bytes: &'a [u8]) -> Self {
        Self(bytes)
    }

    fn take(&mut self, n: usize) -> Result<&'a [u8]> {
        if n > self.0.len() {
            return Err(Malformed);
        }
        let (head, tail) = self.0.split_at(n);
        self.0 = tail;
        Ok(head)
    }

    pub fn u8(&mut self) -> Result<u8> {
        Ok(self.take(1)?[0])
    }

    pub fn u32(&mut self) -> Result<u32> {
        Ok(u32::from_le_bytes(self.take(4)?.try_into().unwrap()))
    }

    pub fn u64(&mut self) -> Result<u64> {
        Ok(u64::from_le_bytes(self.take(8)?.try_into().unwrap()))
    }

    pub fn string(&mut self) -> Result<String> {
        let len = self.u32()? as usize;
        String::from_utf8(self.take(len)?.to_vec()).map_err(|_| Malformed)
    }

    pub fn option<T>(&mut self, read: impl FnOnce(&mut Self) -> Result<T>) -> Result<Option<T>> {
        match self.u8()? {
            0 => Ok(None),
            1 => read(self).map(Some),
            _ => Err(Malformed),
        }
    }

    pub fn pairs(&mut self) -> Result<Vec<(String, String)>> {
        let count = self.u32()?;
        // The count is untrusted, so grow instead of reserving.
        (0..count)
            .map(|_| Ok((self.string()?, self.string()?)))
            .collect()
    }

    pub fn finish(self) -> Result<()> {
        if self.0.is_empty() {
            Ok(())
        } else {
            Err(Malformed)
        }
    }
}

pub trait Writer {
    fn put_u8(&mut self, v: u8);
    fn put_u16(&mut self, v: u16);
    fn put_u32(&mut self, v: u32);
    fn put_u64(&mut self, v: u64);
    fn put_str(&mut self, v: &str);
    fn put_opt_str(&mut self, v: Option<&str>);
    fn put_pairs(&mut self, v: &[(String, String)]);
}

impl Writer for Vec<u8> {
    fn put_u8(&mut self, v: u8) {
        self.push(v);
    }
    fn put_u16(&mut self, v: u16) {
        self.extend_from_slice(&v.to_le_bytes());
    }
    fn put_u32(&mut self, v: u32) {
        self.extend_from_slice(&v.to_le_bytes());
    }
    fn put_u64(&mut self, v: u64) {
        self.extend_from_slice(&v.to_le_bytes());
    }
    fn put_str(&mut self, v: &str) {
        self.put_u32(u32::try_from(v.len()).expect("string over 4 GiB"));
        self.extend_from_slice(v.as_bytes());
    }
    fn put_opt_str(&mut self, v: Option<&str>) {
        self.put_u8(v.is_some() as u8);
        if let Some(v) = v {
            self.put_str(v);
        }
    }
    fn put_pairs(&mut self, v: &[(String, String)]) {
        self.put_u32(v.len() as u32);
        for (name, value) in v {
            self.put_str(name);
            self.put_str(value);
        }
    }
}
